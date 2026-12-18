using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Services;

public class MonitorServiceTests
{
    private readonly StubRecovery _recovery = new();
    private readonly StubRuntime _runtime = new();
    private readonly StubRuns _runs = new();
    private readonly StubMergeProbe _merges = new();
    private readonly StubRunControl _control = new();
    private readonly StubTaskQueue _queue = new();
    private readonly RecordingFiringStarts _starts = new();
    private readonly ListLogger<MonitorService> _logger = new();

    private MonitorService BuildSut(int leaseSeconds = 15, int gateSeconds = 60)
    {
        var services = new ServiceCollection();
        services.AddScoped(_ => new RecoverExpiredCycleLeasesHandler(
            _recovery, _starts, NullLogger<RecoverExpiredCycleLeasesHandler>.Instance));
        services.AddScoped(_ => new ResumeUnstartedFiringsHandler(
            _runtime, _starts, NullLogger<ResumeUnstartedFiringsHandler>.Instance));
        services.AddScoped(_ => new ApproveMergedGatesHandler(
            _runs, _merges, _control, NullLogger<ApproveMergedGatesHandler>.Instance));
        var sp = services.BuildServiceProvider();
        return new MonitorService(
            sp.GetRequiredService<IServiceScopeFactory>(),
            _queue,
            Options.Create(new MonitorOptions { LeaseRecoveryIntervalSeconds = leaseSeconds, GateCheckIntervalSeconds = gateSeconds, OrphanedTaskTimeoutMinutes = 60 }),
            _logger);
    }

    [Fact]
    public async Task FirstTick_RunsLeaseRecoveryUnstartedSweepMergedGatesAndOrphans()
    {
        var freed = new FiringStart(Guid.NewGuid(), Guid.NewGuid());
        _recovery.Result = new LeaseRecovery(1, [Guid.NewGuid()], [freed]);
        var unstarted = new FiringStart(Guid.NewGuid(), Guid.NewGuid());
        _runtime.Unstarted.Add(unstarted);
        var gateRun = new Run { Id = Guid.NewGuid(), Status = RunStatus.WaitingGate, PrUrl = "https://github.com/acme/api/pull/9" };
        _runs.Rows.Add(gateRun);
        _merges.Merged.Add("acme/api#9");
        var orphan = Guid.NewGuid();
        _queue.Orphans.Add(orphan);

        await BuildSut().CheckAsync(CancellationToken.None);

        Assert.Equal([freed, unstarted], _starts.Started);
        Assert.Equal(gateRun.Id, Assert.Single(_control.Resumed));
        Assert.Contains(_logger.Warnings, w => w.Contains(orphan.ToString()));
    }

    [Fact]
    public async Task GateAndOrphanPasses_RunOnlyEveryGateInterval_WhileLeaseAndFiringRunEveryTick()
    {
        var sut = BuildSut(leaseSeconds: 15, gateSeconds: 60);

        await sut.CheckAsync(CancellationToken.None);
        await sut.CheckAsync(CancellationToken.None);
        await sut.CheckAsync(CancellationToken.None);
        await sut.CheckAsync(CancellationToken.None);
        await sut.CheckAsync(CancellationToken.None);

        Assert.Equal(5, _recovery.Calls);
        Assert.Equal(5, _runtime.Calls);
        Assert.Equal(2, _runs.ListCalls);
        Assert.Equal(2, _queue.Calls);
    }

    [Fact]
    public async Task OneFailingPass_DoesNotStopTheRemainingPasses()
    {
        _recovery.Throws = new InvalidOperationException("lease query failed");
        var orphan = Guid.NewGuid();
        _queue.Orphans.Add(orphan);
        var unstarted = new FiringStart(Guid.NewGuid(), Guid.NewGuid());
        _runtime.Unstarted.Add(unstarted);

        await BuildSut().CheckAsync(CancellationToken.None);

        Assert.Equal(unstarted, Assert.Single(_starts.Started));
        Assert.Contains(_logger.Warnings, w => w.Contains(orphan.ToString()));
        Assert.Contains(_logger.Errors, e => e.Contains("lease recovery"));
    }

    [Fact]
    public async Task APassTimingOutOnItsOwnToken_IsLoggedAndDoesNotAbortTheMonitor()
    {
        _runtime.Throws = new OperationCanceledException("db timeout");
        var orphan = Guid.NewGuid();
        _queue.Orphans.Add(orphan);

        await BuildSut().CheckAsync(CancellationToken.None);

        Assert.Contains(_logger.Warnings, w => w.Contains(orphan.ToString()));
        Assert.Contains(_logger.Errors, e => e.Contains("unstarted-firing sweep"));
    }

    private sealed class StubRecovery : ICycleLeaseRecovery
    {
        public int Calls { get; private set; }
        public LeaseRecovery Result { get; set; } = LeaseRecovery.None;
        public Exception? Throws { get; set; }
        public Task<LeaseRecovery> RecoverExpiredAsync(CancellationToken ct = default)
        {
            Calls++;
            if (Throws is not null) throw Throws;
            return Task.FromResult(Result);
        }
    }

    private sealed class StubRuntime : ITriggerRuntime
    {
        public int Calls { get; private set; }
        public List<FiringStart> Unstarted { get; } = [];
        public Exception? Throws { get; set; }
        public Task<Maybe<FactoryOrchestrator.Core.Attachments.FiringDecision>> ApplyAsync(Guid triggerId, FactoryOrchestrator.Core.Attachments.FiringInput input, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<bool> RecordRunStartedAsync(Guid triggerId, Guid firingId, Guid runId, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<IReadOnlyList<FiringStart>> ListUnstartedAsync(TimeSpan olderThan, CancellationToken ct = default)
        {
            Calls++;
            if (Throws is not null) throw Throws;
            return Task.FromResult<IReadOnlyList<FiringStart>>(Unstarted.ToList());
        }
    }

    private sealed class StubRuns : IRunRepository
    {
        public int ListCalls { get; private set; }
        public List<Run> Rows { get; } = [];
        public Task<IReadOnlyList<Run>> ListByStatusAsync(RunStatus status, CancellationToken ct = default)
        {
            ListCalls++;
            return Task.FromResult<IReadOnlyList<Run>>(Rows.Where(r => r.Status == status).ToList());
        }
        public Task<Maybe<Run>> GetByIdAsync(Guid id, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<IReadOnlyList<Run>> ListAsync(Guid? taskId = null, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<(IReadOnlyList<Run> Items, int Total)> ListPagedAsync(
        Guid? taskId = null, RunStatus? status = null, int limit = 25, int offset = 0,
        Guid? projectId = null, string? loopRef = null, string? search = null, CancellationToken ct = default) =>
        throw new NotSupportedException();
        public Task<RunStep> AddStepAsync(RunStep step, CancellationToken ct = default) => throw new NotSupportedException();
        public Task UpdateStepAsync(RunStep step, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<Maybe<RunStep>> GetStepAsync(Guid stepId, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<IReadOnlyList<RunStep>> ListStepsAsync(Guid runId, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<bool> SetPrUrlAsync(Guid runId, string? prUrl, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<Maybe<Run>> FindByPrUrlAsync(string prUrl, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<IReadOnlyList<Run>> ListChildrenAsync(Guid parentRunId, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<RunTreeNode?> GetTreeAsync(Guid runId, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<IReadOnlyList<RunCycle>> GetCyclesAsync(Guid runId, CancellationToken ct = default) =>
            Task.FromResult<IReadOnlyList<RunCycle>>([Runs.PausedCycle.With(runId, Runs.PausedCycle.AsksForTheMerge)]);
    }

    private sealed class StubMergeProbe : IPrMergeProbe
    {
        public HashSet<string> Merged { get; } = [];
        public Task<bool> IsMergedAsync(string repo, int prNumber, CancellationToken ct = default) =>
            Task.FromResult(Merged.Contains($"{repo}#{prNumber}"));
    }

    private sealed class StubRunControl : IRunControl
    {
        public List<Guid> Resumed { get; } = [];
        public Task StartQueuedRunAsync(NewQueuedRun run, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<UnitResult<RunControlFailure>> ResumeGateAsync(Guid runId, GateVerdict verdict, CancellationToken ct = default)
        {
            Resumed.Add(runId);
            return Task.FromResult(UnitResult.Success<RunControlFailure>());
        }
        public Task<Result<RunCancellation, RunControlFailure>> CancelAsync(Guid runId, string reason, CancellationToken ct = default) => throw new NotSupportedException();
    }

    private sealed class StubTaskQueue : ITaskQueue
    {
        public int Calls { get; private set; }
        public List<Guid> Orphans { get; } = [];
        public Task<IReadOnlyList<Guid>> ReleaseOrphanedRunningTasksAsync(TimeSpan staleAfter, CancellationToken ct = default)
        {
            Calls++;
            return Task.FromResult<IReadOnlyList<Guid>>(Orphans.ToList());
        }
        public Task<TaskClaimState?> GetClaimStateAsync(Guid taskId, CancellationToken ct = default) => throw new NotSupportedException();
        public Task EnqueueAsync(Guid taskId, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<RunSlotClaim> TryClaimRunSlotAsync(Guid taskId, Guid claimId, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<bool> BeginSubmittedRunAsync(Guid taskId, FactoryTaskStatus expected, Guid submission, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<bool> RestoreAfterUnstartedRunAsync(Guid taskId, FactoryTaskStatus prior, Guid submission, CancellationToken ct = default, DateTime? orphanReleasedAt = null) => throw new NotSupportedException();
        public Task<bool> ReleaseAsync(Guid taskId, FactoryTaskStatus terminal, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<RunTaskRelease> ReleaseRunTaskAsync(Guid runId, FactoryTaskStatus terminal, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<bool> HandOverClaimAsync(Guid taskId, Guid holderRunId, Guid? fromClaim, Guid? toClaim, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<RewindReentry> TakeOverEndedTaskForRewindAsync(Guid taskId, FactoryTaskStatus observed, Guid rewindClaim, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<bool> FailUnstartedAsync(Guid taskId, string reason, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<int> RequeueAsync(Guid taskId, RerunStart? startFrom = null, CancellationToken ct = default) => throw new NotSupportedException();
        public Task<int> CancelByStatusAsync(FactoryTaskStatus status, CancellationToken ct = default) => throw new NotSupportedException();
    }

    private sealed class RecordingFiringStarts : IFiringStarts
    {
        public List<FiringStart> Started { get; } = [];
        public Task StartAsync(IReadOnlyList<FiringStart> starts, CancellationToken ct)
        {
            Started.AddRange(starts);
            return Task.CompletedTask;
        }
    }

    private sealed class ListLogger<T> : ILogger<T>
    {
        public List<string> Warnings { get; } = [];
        public List<string> Errors { get; } = [];
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => true;
        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter)
        {
            var msg = formatter(state, exception);
            if (logLevel == LogLevel.Warning) Warnings.Add(msg);
            else if (logLevel == LogLevel.Error) Errors.Add(msg);
        }
    }
}
