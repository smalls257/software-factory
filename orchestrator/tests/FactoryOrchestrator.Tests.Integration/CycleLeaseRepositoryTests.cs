using Dapper;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Real Postgres verification of the ACID cycle-lease state machine: SKIP LOCKED claim exclusivity,
/// gate suspend + resume, expired-lease requeue vs exhaustion, and single-tx continuation / Trigger release.
/// </summary>
public sealed class CycleLeaseRepositoryTests(PostgresFixture pg) : IClassFixture<PostgresFixture>
{
    private const string SingleCycleClosure =
        """{"entry_node":"coder","nodes":[],"edges":[],"repeat_config":null}""";

    private const string TwoCycleClosure =
        """{"entry_node":"coder","nodes":[],"edges":[],"repeat_config":{"max_cycles":2}}""";

    private PostgresCycleLeaseRepository Leases() =>
        new(pg.DataSource, NullLogger<PostgresCycleLeaseRepository>.Instance);

    private PostgresCycleLeaseRecovery Recovery() =>
        new(pg.DataSource, NullLogger<PostgresCycleLeaseRecovery>.Instance);

    private PostgresRunControl Control() =>
        new(pg.DataSource, NullLogger<PostgresRunControl>.Instance);

    private async Task<(Guid TaskId, Guid RunId, Guid ClaimId)> SeedQueuedRunAsync(Guid? firingId = null)
    {
        var task = await new TaskRepository(pg.DataSource).CreateAsync(new FactoryTask
        {
            Id = firingId ?? Guid.NewGuid(),
            Title = "cycle lease test",
            Description = "acid test",
            Repo = $"test/repo-{Guid.NewGuid():N}",
            LoopRef = "sf-acceptance@4",
            Status = FactoryTaskStatus.Running,
            ClaimId = Guid.NewGuid(),
            TriggerFiringId = firingId,
        });
        var runId = Guid.NewGuid();
        await Control().StartQueuedRunAsync(
            new NewQueuedRun(runId, task.Id, task.ClaimId, Guid.NewGuid(), "sha256:test"));
        return (task.Id, runId, task.ClaimId!.Value);
    }

    [Fact]
    public async Task ClaimNextAsync_ConcurrentWorkers_ExclusivelyLeasesQueuedCycleOnce()
    {
        var (_, runId, _) = await SeedQueuedRunAsync();
        var sut = Leases();

        var claims = await Task.WhenAll(sut.ClaimNextAsync("w-1"), sut.ClaimNextAsync("w-2"));
        var won = claims.Where(c => c.HasValue && c.Value.RunId == runId).ToList();

        Assert.Single(won);
        Assert.Contains(claims, c => c.HasNoValue);
    }

    [Fact]
    public async Task SuspendAtGate_ThenResumeGate_MakesCycleClaimableWithDecisionState()
    {
        var (_, runId, _) = await SeedQueuedRunAsync();
        var sut = Leases();

        var first = (await sut.ClaimNextAsync("w-gate-1")).Value;
        Assert.Equal(runId, first.RunId);
        var lease = new CycleLeaseKey(first.RunId, first.CycleNumber, first.LeaseToken);

        var suspended = await sut.SuspendAtGateAsync(
            new SuspendGateRequest(lease, "human_gate", """{"pr":12}""", "https://github.com/t/r/pull/12", "Ready"), default);
        Assert.True(suspended.IsSuccess);
        Assert.True((await sut.ClaimNextAsync("w-should-miss")).HasNoValue);

        var resumed = await Control().ResumeGateAsync(runId, new GateVerdict(true, "ship it", "reviewer"));
        Assert.True(resumed.IsSuccess);

        var second = (await sut.ClaimNextAsync("w-gate-2")).Value;
        Assert.Equal(runId, second.RunId);
        Assert.Equal("human_gate", second.ResumeNodeId);
        Assert.Contains("\"approved\": true", second.StateJson);
    }

    [Fact]
    public async Task RecoverExpiredAsync_RequeuesUntilExhausted_ThenFailsWithWorkerLeaseExpired()
    {
        var (taskId, runId, _) = await SeedQueuedRunAsync();
        var claim = (await Leases().ClaimNextAsync("w-dead")).Value;
        Assert.Equal(runId, claim.RunId);

        await using (var conn = await pg.DataSource.OpenConnectionAsync())
            await conn.ExecuteAsync(
                "UPDATE run_cycles SET lease_expires_at = now() - interval '5 minutes' WHERE run_id = @runId",
                new { runId });

        var firstRecovery = await Recovery().RecoverExpiredAsync();
        Assert.Equal(1, firstRecovery.Requeued);
        Assert.Empty(firstRecovery.FailedRunIds);

        var reclaimed = (await Leases().ClaimNextAsync("w-dead-2")).Value;
        Assert.Equal(runId, reclaimed.RunId);

        await using (var conn = await pg.DataSource.OpenConnectionAsync())
            await conn.ExecuteAsync(
                "UPDATE run_cycles SET lease_attempts = @max, lease_expires_at = now() - interval '5 minutes' WHERE run_id = @runId",
                new { runId, max = CycleLeasePolicy.MaxRecoveries });

        var secondRecovery = await Recovery().RecoverExpiredAsync();
        Assert.Contains(runId, secondRecovery.FailedRunIds);

        var task = (await new TaskRepository(pg.DataSource).GetByIdAsync(taskId)).Value;
        var run = (await new RunRepository(pg.DataSource).GetByIdAsync(runId)).Value;
        Assert.Equal(FactoryTaskStatus.Failed, task.Status);
        Assert.Equal(CycleLeasePolicy.ExpiredTerminationReason, run.TerminationReason);
    }

    private async Task ExpireLeaseAsync(Guid runId, int attempts)
    {
        await using var conn = await pg.DataSource.OpenConnectionAsync();
        await conn.ExecuteAsync(
            "UPDATE run_cycles SET lease_attempts = @attempts, lease_expires_at = now() - interval '5 minutes' WHERE run_id = @runId",
            new { runId, attempts });
    }

    [Fact]
    public async Task RecoverExpiredAsync_NamesTheLastFailureTheWorkerReportedAfterLosingItsLease()
    {
        var (_, runId, _) = await SeedQueuedRunAsync();
        var claim = (await Leases().ClaimNextAsync("w-slow-setup")).Value;
        await ExpireLeaseAsync(runId, attempts: 0);
        Assert.Equal(1, (await Recovery().RecoverExpiredAsync()).Requeued);

        var stale = await Leases().CompleteAsync(
            new CycleCompleteRequest(new(runId, claim.CycleNumber, claim.LeaseToken), CycleOutcome.Failed,
                "RuntimeError: git clone failed: Authentication failed", null, null, "{}", null, null, 0),
            TwoCycleClosure);
        Assert.True(stale.IsFailure);
        Assert.Equal(LeaseFailureKind.LeaseLost, stale.Error.Kind);

        await Leases().ClaimNextAsync("w-next");
        await ExpireLeaseAsync(runId, attempts: CycleLeasePolicy.MaxRecoveries);
        await Recovery().RecoverExpiredAsync();

        var run = (await new RunRepository(pg.DataSource).GetByIdAsync(runId)).Value;
        Assert.Contains("worker lease expired", run.Error);
        Assert.Contains("last failure reported by the worker: RuntimeError: git clone failed: Authentication failed", run.Error);
    }

    [Fact]
    public async Task CompleteAsync_InsertsNextCycleOnContinue_AndFreesTriggerOnStop()
    {
        DapperSetup.Configure();
        var projName = $"lease-trg-{Guid.NewGuid():N}";
        await pg.SeedProjectAsync(projName);
        Guid triggerId;
        var activeFiringId = Guid.NewGuid();
        var queuedFiringId = Guid.NewGuid();
        await using (var conn = await pg.DataSource.OpenConnectionAsync())
        {
            var projectId = await conn.ExecuteScalarAsync<Guid>(
                "SELECT id FROM projects WHERE name = @projName", new { projName });
            var trigger = new Trigger(
                Guid.NewGuid(), projectId, "lease-stop", "sf-acceptance@4", "me/app",
                new Dictionary<string, TriggerBinding>(), new FiringSpec.Manual(),
                TriggerState.Active, TriggerApproval.None, TriggerConcurrency.Serialize,
                DateTime.UtcNow, DateTime.UtcNow);
            await new TriggerRepository(pg.DataSource).TryInsertAsync(trigger);
            triggerId = trigger.Id;

            var firingRepo = new TriggerFiringRepository(pg.DataSource);
            await firingRepo.TryInsertAsync(new NewFiring(activeFiringId, triggerId, "manual", "k-active", new Dictionary<string, string>(), FiringOutcome.Started, null));
            await firingRepo.TryInsertAsync(new NewFiring(queuedFiringId, triggerId, "manual", "k-queued", new Dictionary<string, string>(), FiringOutcome.Coalesced, null));

            var runtimeJson = System.Text.Json.JsonSerializer.Serialize(new
            {
                in_flight = new[] { new { firing_id = activeFiringId, run_id = (Guid?)null } },
                pending_firing_id = queuedFiringId,
                awaiting_approval = Array.Empty<Guid>(),
                pending_approved = true,
            });
            await conn.ExecuteAsync(
                "UPDATE triggers SET runtime_json = @runtimeJson::jsonb WHERE id = @triggerId",
                new { runtimeJson, triggerId });
        }

        var (taskId, runId, _) = await SeedQueuedRunAsync(firingId: activeFiringId);
        var claim0 = (await Leases().ClaimNextAsync("w-loop-0")).Value;
        var cont = await Leases().CompleteAsync(
            new CycleCompleteRequest(new(runId, claim0.CycleNumber, claim0.LeaseToken), CycleOutcome.Ok, null, null, "coder", "{}", null, null, 0),
            TwoCycleClosure);
        Assert.True(cont.IsSuccess);
        var continued = Assert.IsType<CycleCompletion.ContinuedAsNew>(cont.Value);
        Assert.Equal(1, continued.NextCycle);

        var claim1 = (await Leases().ClaimNextAsync("w-loop-1")).Value;
        var stop = await Leases().CompleteAsync(
            new CycleCompleteRequest(new(runId, claim1.CycleNumber, claim1.LeaseToken), CycleOutcome.Ok, null, null, "coder", "{}", "done", null, 0),
            TwoCycleClosure);
        Assert.True(stop.IsSuccess);
        var stopped = Assert.IsType<CycleCompletion.LoopStopped>(stop.Value);
        Assert.Equal(RunStatus.Completed, stopped.FinalStatus);
        Assert.Contains(stopped.PendingStarts, s => s.TriggerId == triggerId && s.FiringId == queuedFiringId);
        Assert.Equal(FactoryTaskStatus.Completed, (await new TaskRepository(pg.DataSource).GetByIdAsync(taskId)).Value.Status);
    }

    private static readonly KeptSandbox ReportedSandbox =
        new("octo-factory-abc123", new DateTimeOffset(2026, 12, 18, 14, 30, 0, TimeSpan.Zero));

    private static CycleCompleteRequest Completion(Guid runId, CycleClaim claim, CycleOutcome outcome, KeptSandbox? kept) =>
        new(new(runId, claim.CycleNumber, claim.LeaseToken), outcome, outcome == CycleOutcome.Failed ? "boom" : null,
            null, "coder", "{}", null, null, 0, kept);

    [Fact]
    public async Task FailedCompletion_StoresKeptSandboxOnTheRun()
    {
        var (_, runId, _) = await SeedQueuedRunAsync();
        var claim = (await Leases().ClaimNextAsync("w-keep")).Value;

        var done = await Leases().CompleteAsync(Completion(runId, claim, CycleOutcome.Failed, ReportedSandbox), SingleCycleClosure);

        Assert.Equal(RunStatus.Failed, Assert.IsType<CycleCompletion.LoopStopped>(done.Value).FinalStatus);
        var run = (await new RunRepository(pg.DataSource).GetByIdAsync(runId)).Value;
        Assert.Equal(ReportedSandbox.Name, run.KeptSandboxName);
        Assert.Equal(ReportedSandbox.ExpiresAt, run.KeptSandboxExpiresAt);
    }

    [Fact]
    public async Task CompletionThatContinuesTheLoop_StoresNoKeptSandbox()
    {
        var (_, runId, _) = await SeedQueuedRunAsync();
        try
        {
            var claim = (await Leases().ClaimNextAsync("w-continue")).Value;

            var done = await Leases().CompleteAsync(Completion(runId, claim, CycleOutcome.Ok, ReportedSandbox), TwoCycleClosure);

            Assert.IsType<CycleCompletion.ContinuedAsNew>(done.Value);
            var run = (await new RunRepository(pg.DataSource).GetByIdAsync(runId)).Value;
            Assert.Null(run.KeptSandboxName);
            Assert.Null(run.KeptSandboxExpiresAt);
        }
        finally
        {
            await RetireQueuedCyclesAsync(runId);
        }
    }

    [Fact]
    public async Task CompletedRun_ReportingAKeptSandbox_StoresNothingAndSaysSo()
    {
        var (_, runId, _) = await SeedQueuedRunAsync();
        var claim = (await Leases().ClaimNextAsync("w-ok-keeps")).Value;

        var done = await Leases().CompleteAsync(Completion(runId, claim, CycleOutcome.Ok, ReportedSandbox), SingleCycleClosure);

        var stopped = Assert.IsType<CycleCompletion.LoopStopped>(done.Value);
        Assert.Equal(RunStatus.Completed, stopped.FinalStatus);
        Assert.False(stopped.KeptSandboxRecorded);
        var run = (await new RunRepository(pg.DataSource).GetByIdAsync(runId)).Value;
        Assert.Null(run.KeptSandboxName);
        Assert.Null(run.KeptSandboxExpiresAt);
    }

    [Fact]
    public async Task FailedCompletion_TellsTheWorkerTheSandboxWasRecorded()
    {
        var (_, runId, _) = await SeedQueuedRunAsync();
        var claim = (await Leases().ClaimNextAsync("w-keep-signal")).Value;

        var done = await Leases().CompleteAsync(Completion(runId, claim, CycleOutcome.Failed, ReportedSandbox), SingleCycleClosure);

        Assert.True(Assert.IsType<CycleCompletion.LoopStopped>(done.Value).KeptSandboxRecorded);
    }

    [Fact]
    public async Task FailedCompletion_WithNoKeptSandbox_LeavesTheSignalUnset()
    {
        var (_, runId, _) = await SeedQueuedRunAsync();
        var claim = (await Leases().ClaimNextAsync("w-no-keep")).Value;

        var done = await Leases().CompleteAsync(Completion(runId, claim, CycleOutcome.Failed, null), SingleCycleClosure);

        Assert.Null(Assert.IsType<CycleCompletion.LoopStopped>(done.Value).KeptSandboxRecorded);
    }

    [Fact]
    public async Task FailedCompletion_ForARunThatAlreadyEnded_DropsTheSandboxLoudlyAndSaysSo()
    {
        var (_, runId, _) = await SeedQueuedRunAsync();
        var claim = (await Leases().ClaimNextAsync("w-race")).Value;
        await EndRunBehindTheCycleAsync(runId);
        var log = new ListLogger<PostgresCycleLeaseRepository>();

        var done = await new PostgresCycleLeaseRepository(pg.DataSource, log)
            .CompleteAsync(Completion(runId, claim, CycleOutcome.Failed, ReportedSandbox), SingleCycleClosure);

        Assert.False(Assert.IsType<CycleCompletion.LoopStopped>(done.Value).KeptSandboxRecorded);
        var run = (await new RunRepository(pg.DataSource).GetByIdAsync(runId)).Value;
        Assert.Null(run.KeptSandboxName);
        var warning = Assert.Single(log.Entries, e => e.Level == LogLevel.Warning);
        Assert.Contains(runId.ToString(), warning.Message);
        Assert.Contains(ReportedSandbox.Name, warning.Message);
    }

    // A cancel that wins the race ends the run row while the worker still holds the cycle lease.
    private async Task EndRunBehindTheCycleAsync(Guid runId)
    {
        await using var conn = await pg.DataSource.OpenConnectionAsync();
        await conn.ExecuteAsync("UPDATE runs SET status = 'cancelled', completed_at = now() WHERE id = @runId", new { runId });
    }

    // The fixture's database is shared across tests; a queued cycle left behind would be claimed by the exclusivity test.
    private async Task RetireQueuedCyclesAsync(Guid runId)
    {
        await using var conn = await pg.DataSource.OpenConnectionAsync();
        await conn.ExecuteAsync(
            "UPDATE run_cycles SET status = 'failed', completed_at = now() WHERE run_id = @runId AND status = 'queued'", new { runId });
    }

    private sealed class ListLogger<T> : ILogger<T>
    {
        public List<(LogLevel Level, string Message)> Entries { get; } = [];

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;

        public bool IsEnabled(LogLevel logLevel) => true;

        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter) =>
            Entries.Add((logLevel, formatter(state, exception)));
    }
}
