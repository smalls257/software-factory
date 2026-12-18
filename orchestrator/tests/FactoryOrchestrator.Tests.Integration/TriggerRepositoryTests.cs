using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Infrastructure.Persistence;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class TriggerRepositoryTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    private readonly NpgsqlDataSource _db = NpgsqlDataSource.Create(fx.ConnectionString);

    private async Task<Trigger> SeedTriggerAsync(FiringSpec firing, string name = "on-merge")
    {
        var projectName = $"trg-{Guid.NewGuid():N}";
        await fx.SeedProjectAsync(projectName);
        await using var conn = _db.CreateConnection();
        var projectId = await Dapper.SqlMapper.ExecuteScalarAsync<Guid>(conn, "SELECT id FROM projects WHERE name = @projectName", new { projectName });
        var trigger = new Trigger(Guid.NewGuid(), projectId, name, "sf-acceptance@4", "me/app",
            new Dictionary<string, TriggerBinding> { ["sha"] = new TriggerBinding.FromEvent("commit_sha") },
            firing, TriggerState.Active, TriggerApproval.BeforeStart, TriggerConcurrency.Serialize,
            DateTime.UtcNow, DateTime.UtcNow);
        Assert.True(await new TriggerRepository(_db).TryInsertAsync(trigger));
        return trigger;
    }

    private static NewFiring FiringOf(Guid triggerId, string key, FiringOutcome outcome, Guid? id = null) =>
        new(id ?? Guid.NewGuid(), triggerId, "manual", key, new Dictionary<string, string>(), outcome, null);

    // M2: a firing's run task is claimed under the firing's id, at most once — the second
    // claim is how a retried submission learns it must not submit again.
    [Fact]
    public async Task TaskClaim_CreatesUnderTheCallersIdOnce()
    {
        DapperSetup.Configure();
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        var claim = new TaskRepository(_db);
        var firingId = Guid.NewGuid();
        var ownClaim = Guid.NewGuid();
        FactoryOrchestrator.Core.Models.FactoryTask Task(string description) => new()
        {
            Id = firingId, Title = description, Description = description, Repo = "me/app",
            ProjectId = trigger.ProjectId, LoopRef = "sf-acceptance@4",
            Status = FactoryOrchestrator.Core.Models.FactoryTaskStatus.Running, ClaimId = ownClaim, TriggerFiringId = firingId,
        };

        Assert.True(await claim.TryCreateAsync(Task("first claim")));
        Assert.False(await claim.TryCreateAsync(Task("second claim")));

        var stored = (await claim.GetByIdAsync(firingId)).Value;
        Assert.Equal("first claim", stored.Description);
        Assert.NotNull(stored.TaskNumber);
        // P1: born Running under the submission's own claim, so its retry can tell it apart
        // from another claim's live run.
        Assert.Equal(ownClaim, stored.ClaimId);
        // P3: marked as the firing's, so no requeue path will run it behind the firing's back.
        Assert.Equal(firingId, stored.TriggerFiringId);
    }

    [Fact]
    public async Task InsertedTrigger_ReadsBackWithItsTypedFiringAndBindings()
    {
        var trigger = await SeedTriggerAsync(new FiringSpec.BranchMerge("main"));
        var read = (await new TriggerRepository(_db).GetAsync(trigger.Id)).Value;
        Assert.Equal(new FiringSpec.BranchMerge("main"), read.Firing);
        Assert.Equal(new TriggerBinding.FromEvent("commit_sha"), read.Bindings["sha"]);
        Assert.Equal(TriggerApproval.BeforeStart, read.Approval);
    }

    [Fact]
    public async Task SecondTriggerWithTheSameNameInAProject_IsRefused()
    {
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        Assert.False(await new TriggerRepository(_db).TryInsertAsync(trigger with { Id = Guid.NewGuid() }));
    }

    [Fact]
    public async Task ListByEventKind_ReturnsOnlyThatKind()
    {
        var merge = await SeedTriggerAsync(new FiringSpec.BranchMerge("main"), "m");
        var listed = await new TriggerRepository(_db).ListByEventKindAsync("branch_merge");
        Assert.Contains(listed, t => t.Id == merge.Id);
        Assert.DoesNotContain(listed, t => t.Firing is not FiringSpec.BranchMerge);
    }

    [Fact]
    public async Task UpdatedTrigger_ReadsBackItsNewPolicy_AndDeletedOneIsGone()
    {
        var repo = new TriggerRepository(_db);
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        Assert.True(await repo.UpdateAsync(trigger, trigger with { Concurrency = TriggerConcurrency.AllowParallel }));
        var read = (await repo.GetAsync(trigger.Id)).Value;
        Assert.Equal(TriggerConcurrency.AllowParallel, read.Concurrency);
        await repo.DeleteAsync(trigger.Id);
        Assert.True((await repo.GetAsync(trigger.Id)).HasNoValue);
    }

    // Pause and PATCH each read-modify-write; a PATCH built from a read taken before the
    // pause must not silently resume the Trigger.
    [Fact]
    public async Task UpdateFromAReadTakenBeforeAPause_LeavesTheTriggerPaused()
    {
        var repo = new TriggerRepository(_db);
        var staleRead = await SeedTriggerAsync(new FiringSpec.Manual());
        await repo.SetStateAsync(staleRead.Id, TriggerState.Paused);
        Assert.True(await repo.UpdateAsync(staleRead, staleRead with { Concurrency = TriggerConcurrency.AllowParallel }));
        var read = (await repo.GetAsync(staleRead.Id)).Value;
        Assert.Equal(TriggerState.Paused, read.State);
        Assert.Equal(TriggerConcurrency.AllowParallel, read.Concurrency);
    }

    // m4: an update whose expected configuration another update has since changed writes
    // nothing, so it cannot revert that update's fields.
    [Fact]
    public async Task UpdateFromAReadAnotherUpdateOvertook_WritesNothing()
    {
        var repo = new TriggerRepository(_db);
        var read = await SeedTriggerAsync(new FiringSpec.Manual());
        Assert.True(await repo.UpdateAsync(read, read with { Concurrency = TriggerConcurrency.AllowParallel }));

        var written = await repo.UpdateAsync(read, read with { Approval = TriggerApproval.BeforeStart });

        Assert.False(written);
        var stored = (await repo.GetAsync(read.Id)).Value;
        Assert.Equal(TriggerConcurrency.AllowParallel, stored.Concurrency);
        Assert.Equal(read.Approval, stored.Approval);
    }

    [Fact]
    public async Task SetState_ChangesOnlyTheState()
    {
        var repo = new TriggerRepository(_db);
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        await repo.SetStateAsync(trigger.Id, TriggerState.Paused);
        var read = (await repo.GetAsync(trigger.Id)).Value;
        Assert.Equal(TriggerState.Paused, read.State);
        Assert.Equal(trigger.Concurrency, read.Concurrency);
    }

    [Fact]
    public async Task SameDedupeKeyTwice_IsADuplicate()
    {
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        var repo = new TriggerFiringRepository(_db);
        var payload = new Dictionary<string, string> { ["commit_sha"] = "abc" };
        Assert.Equal(FiringInsert.Inserted, await repo.TryInsertAsync(new NewFiring(Guid.NewGuid(), trigger.Id, "manual", "k1", payload, FiringOutcome.Pending, null)));
        Assert.Equal(FiringInsert.Duplicate, await repo.TryInsertAsync(new NewFiring(Guid.NewGuid(), trigger.Id, "manual", "k1", payload, FiringOutcome.Pending, null)));
    }

    [Fact]
    public async Task RecordOutcome_StampsTheDecision()
    {
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        var repo = new TriggerFiringRepository(_db);
        var older = Guid.NewGuid();
        var newer = Guid.NewGuid();
        await repo.TryInsertAsync(FiringOf(trigger.Id, "a", FiringOutcome.Pending, older));
        await repo.TryInsertAsync(FiringOf(trigger.Id, "b", FiringOutcome.Pending, newer));
        await repo.RecordOutcomeAsync(new FiringOutcomeRecord(older, FiringOutcome.Superseded, $"superseded by {newer}", newer, null));
        var read = (await repo.GetAsync(older)).Value;
        Assert.Equal(FiringOutcome.Superseded, read.Outcome);
        Assert.Equal(newer, read.SupersededBy);
        Assert.NotNull(read.DecidedAt);
    }

    [Fact]
    public async Task ListForTrigger_ReturnsNewestFirstUpToTheLimit()
    {
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        var repo = new TriggerFiringRepository(_db);
        await repo.TryInsertAsync(FiringOf(trigger.Id, "a", FiringOutcome.Pending));
        await Task.Delay(20);
        var newest = Guid.NewGuid();
        await repo.TryInsertAsync(FiringOf(trigger.Id, "b", FiringOutcome.Pending, newest));
        var listed = await repo.ListForTriggerAsync(trigger.Id, 1);
        Assert.Equal(newest, Assert.Single(listed).Id);
    }

    [Fact]
    public async Task UnfinishedWork_IsReportedWhileAFiringAwaitsApproval()
    {
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        var repo = new TriggerFiringRepository(_db);
        Assert.False(await repo.HasUnfinishedWorkAsync(trigger.Id));
        await repo.TryInsertAsync(FiringOf(trigger.Id, "a", FiringOutcome.AwaitingApproval));
        Assert.True(await repo.HasUnfinishedWorkAsync(trigger.Id));
    }

    [Fact]
    public async Task UnfinishedWork_ClearsOnceTheStartedRunCompletes()
    {
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        var repo = new TriggerFiringRepository(_db);
        var runId = await SeedRunAsync(trigger.ProjectId);
        var firingId = Guid.NewGuid();
        await repo.TryInsertAsync(FiringOf(trigger.Id, "a", FiringOutcome.Pending, firingId));
        await repo.RecordOutcomeAsync(new FiringOutcomeRecord(firingId, FiringOutcome.Started, null, null, runId));
        Assert.True(await repo.HasUnfinishedWorkAsync(trigger.Id));
        await using var conn = _db.CreateConnection();
        await Dapper.SqlMapper.ExecuteAsync(conn, "UPDATE runs SET status = 'completed', completed_at = now() WHERE id = @runId", new { runId });
        Assert.False(await repo.HasUnfinishedWorkAsync(trigger.Id));
    }

    // run_id is ON DELETE SET NULL: a started firing whose run row was deleted has nothing left
    // to finish, and counting it as unfinished would refuse DELETE on the Trigger forever.
    [Fact]
    public async Task UnfinishedWork_ClearsWhenTheStartedRunRowIsDeleted()
    {
        var trigger = await SeedTriggerAsync(new FiringSpec.Manual());
        var repo = new TriggerFiringRepository(_db);
        var runId = await SeedRunAsync(trigger.ProjectId);
        var firingId = Guid.NewGuid();
        await repo.TryInsertAsync(FiringOf(trigger.Id, "a", FiringOutcome.Pending, firingId));
        await repo.RecordOutcomeAsync(new FiringOutcomeRecord(firingId, FiringOutcome.Started, null, null, runId));
        await using var conn = _db.CreateConnection();
        await Dapper.SqlMapper.ExecuteAsync(conn, "DELETE FROM runs WHERE id = @runId", new { runId });
        Assert.Null((await repo.GetAsync(firingId)).Value.RunId);
        Assert.False(await repo.HasUnfinishedWorkAsync(trigger.Id));
    }

    private async Task<Guid> SeedRunAsync(Guid projectId)
    {
        var taskId = Guid.NewGuid();
        var runId = Guid.NewGuid();
        await using var conn = _db.CreateConnection();
        await Dapper.SqlMapper.ExecuteAsync(conn, "INSERT INTO tasks (id, project_id, title, repo, loop_ref) VALUES (@taskId, @projectId, 't', 'me/app', 'sf-acceptance@4')", new { taskId, projectId });
        await Dapper.SqlMapper.ExecuteAsync(conn, "INSERT INTO runs (id, task_id) VALUES (@runId, @taskId)", new { runId, taskId });
        return runId;
    }

    [Fact]
    public async Task WebhookReceipt_UpsertsTheLatestTime()
    {
        var repo = new WebhookReceiptRepository(_db);
        var key = $"me/app-{Guid.NewGuid():N}";
        Assert.Null(await repo.LastReceivedAsync(key, "branch_merge"));
        await repo.RecordAsync(key, "branch_merge");
        Assert.NotNull(await repo.LastReceivedAsync(key, "branch_merge"));
    }
}
