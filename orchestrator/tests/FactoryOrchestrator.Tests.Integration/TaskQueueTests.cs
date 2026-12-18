using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Integration;

public sealed class TaskQueueTests(PostgresFixture pg) : IClassFixture<PostgresFixture>, IAsyncLifetime
{
    static TaskQueueTests()
    {
        DapperSetup.Configure();
    }

    // Track every task id seeded in this test so DisposeAsync can delete them,
    // preventing Running rows from one test polluting the cap count in the next.
    private readonly List<Guid> _seededTaskIds = [];

    public Task InitializeAsync() => Task.CompletedTask;

    public async Task DisposeAsync()
    {
        if (_seededTaskIds.Count == 0) return;
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        // Clear source_run_id first so the FK allows run deletion, then delete
        // run rows, then tasks — in dependency order.
        cmd.CommandText = """
            UPDATE tasks SET source_run_id = NULL WHERE id = ANY(@ids);
            DELETE FROM runs WHERE task_id = ANY(@ids);
            DELETE FROM tasks WHERE id = ANY(@ids)
            """;
        cmd.Parameters.AddWithValue("ids", _seededTaskIds.ToArray());
        await cmd.ExecuteNonQueryAsync();
    }

    private TaskQueue NewQueue(int cap = 5) => new(
        pg.DataSource,
        Options.Create(new SchedulerOptions { MaxConcurrency = cap }),
        NullLogger<TaskQueue>.Instance);

    private async Task<Guid> SeedTaskAsync(FactoryTaskStatus status, Guid? sourceRunId = null, Guid? projectId = null)
    {
        var id = Guid.NewGuid();
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = """
            INSERT INTO tasks (id, title, description, repo, loop_ref, priority, status,
                               created_at, updated_at, created_by, source_run_id, project_id)
            VALUES (@id, 't', 'd', 'r', 'sf-acceptance@4', 1, @status::text, now(), now(), 'test', @src, @project)
            """;
        cmd.Parameters.AddWithValue("id", id);
        cmd.Parameters.AddWithValue("status", status.ToString());
        cmd.Parameters.AddWithValue("src", (object?)sourceRunId ?? DBNull.Value);
        cmd.Parameters.AddWithValue("project", (object?)projectId ?? DBNull.Value);
        await cmd.ExecuteNonQueryAsync();
        _seededTaskIds.Add(id);
        return id;
    }

    private async Task<Guid> SeedProjectAsync()
    {
        var id = Guid.NewGuid();
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = """
            INSERT INTO projects (id, name, status, created_at, updated_at)
            VALUES (@id, @name, 'Active', now(), now())
            """;
        cmd.Parameters.AddWithValue("id", id);
        cmd.Parameters.AddWithValue("name", $"task-queue-test-{id:N}");
        await cmd.ExecuteNonQueryAsync();
        return id;
    }

    // --- Moved status transitions (single-writer ownership) ---

    // N3: a reused task's own status survives a submitted run that did not start.
    [Fact]
    public async Task BeginSubmittedRun_FromTheStatusRead_IsPutBackByThatSubmissionsRestore()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Completed);
        var submission = Guid.NewGuid();
        var sut = NewQueue();

        Assert.True(await sut.BeginSubmittedRunAsync(id, FactoryTaskStatus.Completed, submission));
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(id));
        Assert.True(await sut.RestoreAfterUnstartedRunAsync(id, FactoryTaskStatus.Completed, submission));

        Assert.Equal(FactoryTaskStatus.Completed, await ReadStatusAsync(id));
        Assert.False(await sut.BeginSubmittedRunAsync(Guid.NewGuid(), FactoryTaskStatus.Completed, submission));
    }

    // Item 1: Begin is a compare-and-set on the status the submission read; a task that moved
    // since (enqueued, claimed) is left as the other actor left it.
    [Fact]
    public async Task BeginSubmittedRun_OnAStatusThatChangedSinceTheRead_WritesNothing()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Queued);

        Assert.False(await NewQueue().BeginSubmittedRunAsync(id, FactoryTaskStatus.Hold, Guid.NewGuid()));
        Assert.Equal(FactoryTaskStatus.Queued, await ReadStatusAsync(id));
    }

    // P1: on a task already Running, Begin only re-asserts the caller's own claim (a repeat of
    // the same submission). Another claim's Running is a live run, left exactly as it is.
    [Fact]
    public async Task BeginSubmittedRun_OnARunningTask_ReassertsOnlyItsOwnClaim()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Completed);
        var owner = Guid.NewGuid();
        var sut = NewQueue();
        Assert.True(await sut.BeginSubmittedRunAsync(id, FactoryTaskStatus.Completed, owner));

        Assert.False(await sut.BeginSubmittedRunAsync(id, FactoryTaskStatus.Running, Guid.NewGuid()));
        Assert.True(await sut.BeginSubmittedRunAsync(id, FactoryTaskStatus.Running, owner));

        var after = (await new TaskRepository(pg.DataSource).GetByIdAsync(id)).Value;
        Assert.Equal((FactoryTaskStatus.Running, (Guid?)owner), (after.Status, after.ClaimId));
    }

    // Every release only ever ends a task: a non-terminal status is a caller bug, refused before
    // any row is touched, by the run-bound and claim-bound releases as by ReleaseAsync.
    [Theory]
    [InlineData(FactoryTaskStatus.Running)]
    [InlineData(FactoryTaskStatus.Queued)]
    [InlineData(FactoryTaskStatus.Hold)]
    public async Task EveryRelease_RefusesANonTerminalStatus(FactoryTaskStatus notTerminal)
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Running);
        var sut = NewQueue();

        await Assert.ThrowsAsync<ArgumentException>(() => sut.ReleaseRunTaskAsync(Guid.NewGuid(), notTerminal));
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(id));
    }

    // Item 1: a restore undoes only its own submission's Begin. Once the task has left Running
    // and been claimed by the scheduler, the claim is live and no stale restore may overwrite it.
    [Fact]
    public async Task RestoreAfterUnstartedRun_NeverOverwritesARunningThatIsNotItsOwn()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Hold);
        var submission = Guid.NewGuid();
        var sut = NewQueue();
        Assert.True(await sut.BeginSubmittedRunAsync(id, FactoryTaskStatus.Hold, submission));
        Assert.False(await sut.RestoreAfterUnstartedRunAsync(id, FactoryTaskStatus.Hold, Guid.NewGuid()));

        await sut.RequeueAsync(id);
        Assert.Equal(RunSlotClaim.Claimed, await sut.TryClaimRunSlotAsync(id, Guid.NewGuid()));

        Assert.False(await sut.RestoreAfterUnstartedRunAsync(id, FactoryTaskStatus.Hold, submission));
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(id));
    }

    // N1: a task left Running with no run -- a submitted run whose start outcome an outage hid,
    // a process death between making a task Running and starting its workflow (scheduler or
    // SubmitRun alike) -- holds a scheduler slot forever unless released. "Running, untouched
    // past the timeout, no open run and no run since" is released, whatever its blueprint
    // (reversibly: see OrphanReleasedTask_IsRevivedByItsLateRun_AndReleasedByItsCompletion).
    // A live lifecycle child is Running with source_run_id still NULL -- it is stamped only when
    // the child ends -- so its open run, not the source_run_id exclusion, is what keeps it.
    [Fact]
    public async Task ReleaseOrphanedRunningTasks_ReleasesOnlyStaleTopLevelTasksWithNoRun()
    {
        var orphan = await SeedStaleRunningTaskAsync("sdk-custom", TimeSpan.FromHours(2));
        var withRun = await SeedStaleRunningTaskAsync("sdk-custom", TimeSpan.FromHours(2));
        await SeedRunAsync(withRun, startedAgo: TimeSpan.FromMinutes(30));
        var withOnlyAnOlderRun = await SeedStaleRunningTaskAsync("sdk-custom", TimeSpan.FromHours(2));
        await SeedRunAsync(withOnlyAnOlderRun, startedAgo: TimeSpan.FromHours(5), completed: true);
        var recent = await SeedStaleRunningTaskAsync("sdk-custom", TimeSpan.FromMinutes(5));
        var otherBlueprint = await SeedStaleRunningTaskAsync("b", TimeSpan.FromHours(2));
        var liveLifecycleChild = await SeedStaleRunningTaskAsync("b", TimeSpan.FromHours(2));
        await SeedRunAsync(liveLifecycleChild, startedAgo: TimeSpan.FromHours(2.5));
        // A live run (no completed_at) that started before the task was last touched -- a title
        // edit or project move bumps updated_at -- is still the task's run: not an orphan.
        var editedWhileRunning = await SeedStaleRunningTaskAsync("sdk-custom", TimeSpan.FromHours(2));
        await SeedRunAsync(editedWhileRunning, startedAgo: TimeSpan.FromHours(3));

        var released = await NewQueue().ReleaseOrphanedRunningTasksAsync(TimeSpan.FromHours(1));

        Assert.Equal(new[] { orphan, withOnlyAnOlderRun, otherBlueprint }.Order(), released.Order());
        Assert.Equal(FactoryTaskStatus.Failed, await ReadStatusAsync(otherBlueprint));
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(withRun));
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(recent));
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(liveLifecycleChild));
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(editedWhileRunning));
    }

    // Residual (b): a task requeued while Running and claimed again belongs to its new claim,
    // even before the new attempt has written its run row. The old run's recovery must not
    // release it; the new run's release (recovery or its own) still does.
    [Fact]
    public async Task ReleaseRunTask_ReleasesOnlyUnderTheClaimItsRunWasMadeUnder()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Queued);
        var queue = NewQueue();
        Guid firstClaim = Guid.NewGuid(), secondClaim = Guid.NewGuid();
        Assert.Equal(RunSlotClaim.Claimed, await queue.TryClaimRunSlotAsync(id, firstClaim));
        var oldRunId = await TestRunSeed.InsertRunAsync(pg.DataSource, id, claimId: firstClaim);
        await queue.RequeueAsync(id);
        Assert.Equal(RunSlotClaim.Claimed, await queue.TryClaimRunSlotAsync(id, secondClaim));

        var missed = await queue.ReleaseRunTaskAsync(oldRunId, FactoryTaskStatus.Failed);
        Assert.False(missed.Released);
        Assert.Equal((FactoryTaskStatus.Running, secondClaim, firstClaim), (missed.TaskStatus!.Value, missed.TaskClaimId!.Value, missed.RunClaimId!.Value));
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(id));

        var newRunId = await TestRunSeed.InsertRunAsync(pg.DataSource, id, claimId: secondClaim);
        Assert.False((await queue.ReleaseRunTaskAsync(oldRunId, FactoryTaskStatus.Failed)).Released);
        Assert.True((await queue.ReleaseRunTaskAsync(newRunId, FactoryTaskStatus.Completed)).Released);
        Assert.Equal(FactoryTaskStatus.Completed, await ReadStatusAsync(id));
    }

    // Claim-token item 1: a run records the claim it was started under (carried in from the
    // write into Running), not whatever claim the task has when the row is written. Requeued
    // and claimed again between a Begin and the first run's row, the task belongs to the new
    // claim, and the first run's recovery must not release it.
    [Fact]
    public async Task ARunRecordsTheClaimItWasStartedUnder_SoALaterClaimIsNotReleasedByIt()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Completed);
        var begun = Guid.NewGuid();
        var queue = NewQueue();
        Assert.True(await queue.BeginSubmittedRunAsync(id, FactoryTaskStatus.Completed, begun));
        await queue.RequeueAsync(id);
        Assert.Equal(RunSlotClaim.Claimed, await queue.TryClaimRunSlotAsync(id, Guid.NewGuid()));

        var firstRunId = await TestRunSeed.InsertRunAsync(pg.DataSource, id, claimId: begun);

        Assert.Equal(begun, (await new RunRepository(pg.DataSource).GetByIdAsync(firstRunId)).Value.ClaimId);
        Assert.False((await queue.ReleaseRunTaskAsync(firstRunId, FactoryTaskStatus.Failed)).Released);
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(id));
    }

    // A task written Running by its creator (a submission's own task, a lifecycle child) has no
    // claim, and neither has its run: the two still match, so its recovery releases it.
    [Fact]
    public async Task ReleaseRunTask_ReleasesATaskBornRunningWithItsUnclaimedRun()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Running);
        var runId = await TestRunSeed.InsertRunAsync(pg.DataSource, id);

        Assert.True((await NewQueue().ReleaseRunTaskAsync(runId, FactoryTaskStatus.Failed)).Released);
        Assert.Equal(FactoryTaskStatus.Failed, await ReadStatusAsync(id));
    }

    // A run's own end releases its task in the same Postgres transaction, so any closed run
    // never explains a still-Running task (no Temporal event grace window).
    [Fact]
    public async Task ReleaseOrphanedRunningTasks_ReleasesStaleRunningTaskWhoseRunClosed()
    {
        var withOldClosedRun = await SeedStaleRunningTaskAsync("b", TimeSpan.FromHours(3));
        await SeedRunAsync(withOldClosedRun, startedAgo: TimeSpan.FromHours(2.5), completedAgo: TimeSpan.FromHours(2));
        var withRecentClosedRun = await SeedStaleRunningTaskAsync("b", TimeSpan.FromHours(3));
        await SeedRunAsync(withRecentClosedRun, startedAgo: TimeSpan.FromHours(2.5), completedAgo: TimeSpan.FromMinutes(5));

        var released = await NewQueue().ReleaseOrphanedRunningTasksAsync(TimeSpan.FromHours(1));

        Assert.Contains(withOldClosedRun, released);
        Assert.Contains(withRecentClosedRun, released);
    }

    private async Task<Guid> SeedStaleRunningTaskAsync(string loopRef, TimeSpan untouchedFor, Guid? sourceRunId = null)
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Running, sourceRunId);
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "UPDATE tasks SET loop_ref = @lr, updated_at = now() - @age WHERE id = @id";
        cmd.Parameters.AddWithValue("lr", loopRef);
        cmd.Parameters.AddWithValue("age", untouchedFor);
        cmd.Parameters.AddWithValue("id", id);
        await cmd.ExecuteNonQueryAsync();
        return id;
    }

    private async Task<Guid> SeedRunAsync(Guid taskId, TimeSpan startedAgo, bool completed = false, TimeSpan? completedAgo = null)
    {
        var runId = Guid.NewGuid();
        var isCompleted = completed || completedAgo is not null;
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = isCompleted
            ? "INSERT INTO runs (id, task_id, status, attempt, started_at, completed_at) VALUES (@id, @task, 'completed', 1, now() - @ago, now() - @doneAgo)"
            : "INSERT INTO runs (id, task_id, status, attempt, started_at) VALUES (@id, @task, 'running', 1, now() - @ago)";
        cmd.Parameters.AddWithValue("id", runId);
        cmd.Parameters.AddWithValue("task", taskId);
        cmd.Parameters.AddWithValue("ago", startedAgo);
        cmd.Parameters.AddWithValue("doneAgo", completedAgo ?? startedAgo);
        await cmd.ExecuteNonQueryAsync();
        return runId;
    }

    // A denied claim means scheduled work is waiting on capacity -- operator-relevant, so it is
    // logged at Information (Debug is off in production), naming the task and the cap.
    [Fact]
    public async Task DeniedClaim_IsLoggedAtInformation()
    {
        await SeedTaskAsync(FactoryTaskStatus.Running);
        var waiting = await SeedTaskAsync(FactoryTaskStatus.Queued);
        var log = new LevelCapturingLogger();
        var sut = new TaskQueue(pg.DataSource, Options.Create(new SchedulerOptions { MaxConcurrency = 0 }), log);

        Assert.Equal(RunSlotClaim.CapFull, await sut.TryClaimRunSlotAsync(waiting, Guid.NewGuid()));

        Assert.Contains(log.Entries, e => e.Level == Microsoft.Extensions.Logging.LogLevel.Information && e.Message.Contains("DENIED") && e.Message.Contains(waiting.ToString()));
    }

    private sealed class LevelCapturingLogger : Microsoft.Extensions.Logging.ILogger<TaskQueue>
    {
        public List<(Microsoft.Extensions.Logging.LogLevel Level, string Message)> Entries { get; } = [];
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(Microsoft.Extensions.Logging.LogLevel logLevel) => true;
        public void Log<TState>(Microsoft.Extensions.Logging.LogLevel logLevel, Microsoft.Extensions.Logging.EventId eventId, TState state, Exception? exception, Func<TState, Exception?, string> formatter) =>
            Entries.Add((logLevel, formatter(state, exception)));
    }

    // Item 6: the scheduler claims only Queued tasks (GetQueuedUnblockedAsync lists Queued). A
    // task moved to Hold between that list and the claim -- held for review, a Jira-created task
    // awaiting submission -- must not be claimed and started.
    [Fact]
    public async Task TryClaimRunSlot_NeverClaimsAHeldTask()
    {
        var held = await SeedTaskAsync(FactoryTaskStatus.Hold);

        Assert.Equal(RunSlotClaim.NoLongerQueued, await NewQueue().TryClaimRunSlotAsync(held, Guid.NewGuid()));
        Assert.Equal(FactoryTaskStatus.Hold, await ReadStatusAsync(held));
    }

    // Item 3: the claim's label comes from one statement, so it describes one snapshot. A task
    // that is no longer Queued is NoLongerQueued whatever the cap says -- a full cap would not
    // have let it be claimed either, but the scheduler must not stop its cycle on its account.
    [Fact]
    public async Task TryClaimRunSlot_ATaskNotQueuedIsNoLongerQueued_EvenWhenTheCapIsFull()
    {
        await SeedTaskAsync(FactoryTaskStatus.Running);
        var held = await SeedTaskAsync(FactoryTaskStatus.Hold);
        var queued = await SeedTaskAsync(FactoryTaskStatus.Queued);
        var full = NewQueue(cap: 0);

        Assert.Equal(RunSlotClaim.NoLongerQueued, await full.TryClaimRunSlotAsync(held, Guid.NewGuid()));
        Assert.Equal(RunSlotClaim.CapFull, await full.TryClaimRunSlotAsync(queued, Guid.NewGuid()));
        Assert.Equal(RunSlotClaim.NoLongerQueued, await full.TryClaimRunSlotAsync(Guid.NewGuid(), Guid.NewGuid()));
    }

    // Under READ COMMITTED a task cancelled after the claim's statement began but before it
    // locked the row is skipped by the UPDATE's re-check; the label must come from that locked
    // row too (NoLongerQueued), not from the statement's older snapshot (CapFull), or the
    // scheduler ends its cycle early.
    [Fact]
    public async Task TryClaimRunSlot_ATaskCancelledWhileTheClaimWaitsOnItsRow_IsNoLongerQueued()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Queued);
        await using var other = pg.DataSource.OpenConnection();
        await using var cancelling = await other.BeginTransactionAsync();
        await using (var cancel = new Npgsql.NpgsqlCommand("UPDATE tasks SET status = 'Cancelled' WHERE id = @id", other, cancelling))
        {
            cancel.Parameters.AddWithValue("id", id);
            await cancel.ExecuteNonQueryAsync();
        }

        var claim = NewQueue().TryClaimRunSlotAsync(id, Guid.NewGuid());
        await Task.Delay(500);
        Assert.False(claim.IsCompleted);
        await cancelling.CommitAsync();

        Assert.Equal(RunSlotClaim.NoLongerQueued, await claim.WaitAsync(TimeSpan.FromSeconds(10)));
    }

    [Fact]
    public async Task Release_FromHold_Cancels()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Hold);
        var sut = NewQueue();

        await sut.ReleaseAsync(id, FactoryTaskStatus.Cancelled);

        Assert.Equal(FactoryTaskStatus.Cancelled, await ReadStatusAsync(id));
    }

    [Fact]
    public async Task CancelByStatus_OnlyTouchesMatchingRows()
    {
        var queued = await SeedTaskAsync(FactoryTaskStatus.Queued);
        var running = await SeedTaskAsync(FactoryTaskStatus.Running);
        var sut = NewQueue();

        var affected = await sut.CancelByStatusAsync(FactoryTaskStatus.Queued);

        Assert.Equal(1, affected);
        Assert.Equal(FactoryTaskStatus.Cancelled, await ReadStatusAsync(queued));
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(running));
    }

    // Item 4: a non-NULL claim_id means "currently owned". Every transition out of Running that
    // is not itself a claim -- requeue, release, restore, cancel, the orphan sweep -- clears it.
    public static IEnumerable<object[]> TransitionsOutOfRunning() =>
    [
        ["requeue"], ["release"], ["release recovered run"], ["restore"], ["cancel by status"],
    ];

    [Theory]
    [MemberData(nameof(TransitionsOutOfRunning))]
    public async Task EveryTransitionOutOfRunning_ClearsTheClaim(string transition)
    {
        var projectId = await SeedProjectAsync();
        var id = await SeedTaskAsync(FactoryTaskStatus.Completed, projectId: projectId);
        var claim = Guid.NewGuid();
        var queue = NewQueue();
        Assert.True(await queue.BeginSubmittedRunAsync(id, FactoryTaskStatus.Completed, claim));

        await LeaveRunningAsync(queue, id, claim, transition);

        Assert.NotEqual(FactoryTaskStatus.Running, await ReadStatusAsync(id));
        Assert.Null(await ReadClaimAsync(id));
    }

    [Fact]
    public async Task TheOrphanSweep_ClearsTheClaim()
    {
        var id = await SeedStaleRunningTaskAsync("b", TimeSpan.FromHours(2));
        await using (var conn = pg.DataSource.OpenConnection())
        await using (var cmd = new Npgsql.NpgsqlCommand("UPDATE tasks SET claim_id = gen_random_uuid() WHERE id = @id", conn))
        {
            cmd.Parameters.AddWithValue("id", id);
            await cmd.ExecuteNonQueryAsync();
        }

        Assert.Contains(id, await NewQueue().ReleaseOrphanedRunningTasksAsync(TimeSpan.FromHours(1)));
        Assert.Null(await ReadClaimAsync(id));
    }

    private Task LeaveRunningAsync(TaskQueue queue, Guid id, Guid claim, string transition) => transition switch
    {
        "release recovered run" => ReleaseThroughARecoveredRunAsync(queue, id, claim),
        "requeue" => queue.RequeueAsync(id),
        "release" => queue.ReleaseAsync(id, FactoryTaskStatus.Completed),
        "restore" => queue.RestoreAfterUnstartedRunAsync(id, FactoryTaskStatus.Completed, claim),
        "cancel by status" => queue.CancelByStatusAsync(FactoryTaskStatus.Running),
        _ => throw new ArgumentOutOfRangeException(nameof(transition), transition, null),
    };

    private async Task ReleaseThroughARecoveredRunAsync(TaskQueue queue, Guid id, Guid claim)
    {
        var runId = await TestRunSeed.InsertRunAsync(pg.DataSource, id, claimId: claim);
        Assert.True((await queue.ReleaseRunTaskAsync(runId, FactoryTaskStatus.Failed)).Released);
    }

    private async Task<Guid?> ReadClaimAsync(Guid id)
    {
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = new Npgsql.NpgsqlCommand("SELECT claim_id FROM tasks WHERE id = @id", conn);
        cmd.Parameters.AddWithValue("id", id);
        return await cmd.ExecuteScalarAsync() as Guid?;
    }

    private async Task<string?> ReadStartFromAsync(Guid id)
    {
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "SELECT loop_params_json->>'start_from' FROM tasks WHERE id=@id";
        cmd.Parameters.AddWithValue("id", id);
        return await cmd.ExecuteScalarAsync() as string;
    }

    private async Task SetStatusAsync(Guid id, FactoryTaskStatus status)
    {
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "UPDATE tasks SET status=@status WHERE id=@id";
        cmd.Parameters.AddWithValue("id", id);
        cmd.Parameters.AddWithValue("status", status.ToString());
        await cmd.ExecuteNonQueryAsync();
    }

    private async Task<FactoryTaskStatus> ReadStatusAsync(Guid id)
    {
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "SELECT status FROM tasks WHERE id=@id";
        cmd.Parameters.AddWithValue("id", id);
        var s = (string)(await cmd.ExecuteScalarAsync())!;
        return Enum.Parse<FactoryTaskStatus>(s);
    }

    [Fact]
    public async Task Enqueue_FromHold_TransitionsToQueued()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Hold);
        var sut = NewQueue();

        await sut.EnqueueAsync(id);

        Assert.Equal(FactoryTaskStatus.Queued, await ReadStatusAsync(id));
    }

    [Fact]
    public async Task Enqueue_FromQueued_IsIdempotent()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Queued);
        var sut = NewQueue();

        await sut.EnqueueAsync(id);

        Assert.Equal(FactoryTaskStatus.Queued, await ReadStatusAsync(id));
    }

    [Fact]
    public async Task Requeue_FromRunning_TransitionsToQueued()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Running);
        var sut = NewQueue();

        await sut.RequeueAsync(id);

        Assert.Equal(FactoryTaskStatus.Queued, await ReadStatusAsync(id));
    }

    [Fact]
    public async Task Requeue_FromFailed_TransitionsToQueued()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Failed);
        var sut = NewQueue();

        await sut.RequeueAsync(id);

        Assert.Equal(FactoryTaskStatus.Queued, await ReadStatusAsync(id));
    }

    [Fact]
    public async Task Requeue_RecordsWhereTheRerunStarts_AndKeepsItWhenAClaimIsUndone()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Failed);
        var sut = NewQueue();

        await sut.RequeueAsync(id, RerunStart.SavedWork);
        Assert.Equal("saved_work", await ReadStartFromAsync(id));

        await SetStatusAsync(id, FactoryTaskStatus.Running);
        await sut.RequeueAsync(id);
        Assert.Equal("saved_work", await ReadStartFromAsync(id));

        await SetStatusAsync(id, FactoryTaskStatus.Failed);
        await sut.RequeueAsync(id, RerunStart.Main);
        Assert.Null(await ReadStartFromAsync(id));
    }

    [Fact]
    public async Task Requeue_FromCompleted_IsNoOp()
    {
        // Regression for tracker #55: a mocked ITaskQueue can't falsify the
        // `WHERE status IN ('Running','Failed')` guard. Only a real row proves
        // a Completed task is rejected instead of silently reporting success.
        var id = await SeedTaskAsync(FactoryTaskStatus.Completed);
        var sut = NewQueue();

        var affected = await sut.RequeueAsync(id);

        Assert.Equal(0, affected);
        Assert.Equal(FactoryTaskStatus.Completed, await ReadStatusAsync(id));
    }

    [Theory]
    [InlineData(FactoryTaskStatus.Completed)]
    [InlineData(FactoryTaskStatus.Failed)]
    [InlineData(FactoryTaskStatus.Cancelled)]
    public async Task Release_FromRunning_StampsTerminalStatus(FactoryTaskStatus terminal)
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Running);
        var sut = NewQueue();

        await sut.ReleaseAsync(id, terminal);

        Assert.Equal(terminal, await ReadStatusAsync(id));
    }

    [Theory]
    [InlineData(FactoryTaskStatus.Queued)]
    [InlineData(FactoryTaskStatus.Hold)]
    [InlineData(FactoryTaskStatus.Running)]
    public async Task Release_RejectsNonTerminalStatus(FactoryTaskStatus status)
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Running);
        var sut = NewQueue();

        await Assert.ThrowsAsync<ArgumentException>(
            () => sut.ReleaseAsync(id, status));
    }

    [Fact]
    public async Task Release_FromQueued_IsNoOp_StatusUnchanged()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Queued);
        var sut = NewQueue();

        await sut.ReleaseAsync(id, FactoryTaskStatus.Completed);

        Assert.Equal(FactoryTaskStatus.Queued, await ReadStatusAsync(id));
    }

    // --- TryClaimRunSlotAsync ---

    [Fact]
    public async Task TryClaimRunSlot_BelowCap_ReturnsTrue_StatusRunning()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Queued);
        var sut = NewQueue(cap: 5);

        var claimed = await sut.TryClaimRunSlotAsync(id, Guid.NewGuid());

        Assert.Equal(RunSlotClaim.Claimed, claimed);
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(id));
    }

    [Fact]
    public async Task TryClaimRunSlot_AtCap_ReturnsFalse_StatusUnchanged()
    {
        // Cap=2, seed 2 Running top-level tasks (no source_run_id).
        await SeedTaskAsync(FactoryTaskStatus.Running);
        await SeedTaskAsync(FactoryTaskStatus.Running);
        var queuedId = await SeedTaskAsync(FactoryTaskStatus.Queued);
        var sut = NewQueue(cap: 2);

        var claimed = await sut.TryClaimRunSlotAsync(queuedId, Guid.NewGuid());

        Assert.Equal(RunSlotClaim.CapFull, claimed);
        Assert.Equal(FactoryTaskStatus.Queued, await ReadStatusAsync(queuedId));
    }

    [Fact]
    public async Task TryClaimRunSlot_TaskAlreadyRunning_ReturnsFalse()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Running);
        var sut = NewQueue(cap: 5);

        var claimed = await sut.TryClaimRunSlotAsync(id, Guid.NewGuid());

        Assert.Equal(RunSlotClaim.NoLongerQueued, claimed);
    }

    [Fact]
    public async Task TryClaimRunSlot_TaskCancelled_ReturnsFalse()
    {
        var id = await SeedTaskAsync(FactoryTaskStatus.Cancelled);
        var sut = NewQueue(cap: 5);

        var claimed = await sut.TryClaimRunSlotAsync(id, Guid.NewGuid());

        Assert.Equal(RunSlotClaim.NoLongerQueued, claimed);
    }

    [Fact]
    public async Task TryClaimRunSlot_LifecycleChildrenIgnored_InCount()
    {
        // Seed a parent task + run row to satisfy the source_run_id FK.
        var parentRunId = Guid.NewGuid();
        var parentTaskId = await SeedTaskAsync(FactoryTaskStatus.Running);
        await using (var conn = pg.DataSource.OpenConnection())
        {
            await using var runCmd = conn.CreateCommand();
            runCmd.CommandText = """
                INSERT INTO runs (id, task_id, started_at, attempt)
                VALUES (@id, @tid, now(), 1)
                """;
            runCmd.Parameters.AddWithValue("id", parentRunId);
            runCmd.Parameters.AddWithValue("tid", parentTaskId);
            await runCmd.ExecuteNonQueryAsync();
        }

        // 5 lifecycle child tasks Running with source_run_id != NULL — shouldn't count toward cap.
        for (var i = 0; i < 5; i++)
            await SeedTaskAsync(FactoryTaskStatus.Running, sourceRunId: parentRunId);

        // Cap=2, 1 top-level Running (parent), 5 children excluded. Claim should succeed.
        var queuedId = await SeedTaskAsync(FactoryTaskStatus.Queued);
        var sut = NewQueue(cap: 2);

        var claimed = await sut.TryClaimRunSlotAsync(queuedId, Guid.NewGuid());

        Assert.Equal(RunSlotClaim.Claimed, claimed);
        Assert.Equal(FactoryTaskStatus.Running, await ReadStatusAsync(queuedId));
        // Verify parent was counted (1 before claim + 1 from claim = 2 = cap).
        Assert.Equal(2, await CountTopLevelRunningAsync());
    }

    private async Task<int> CountTopLevelRunningAsync()
    {
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "SELECT COUNT(*) FROM tasks WHERE status='Running' AND source_run_id IS NULL AND id = ANY(@ids)";
        cmd.Parameters.AddWithValue("ids", _seededTaskIds.ToArray());
        return (int)(long)(await cmd.ExecuteScalarAsync())!;
    }

    [Fact]
    public async Task TryClaimRunSlot_ConcurrentClaims_NeverExceedsCap()
    {
        const int cap = 3;
        const int parallel = 10;
        var sut = NewQueue(cap: cap);
        var ids = new List<Guid>();
        for (var i = 0; i < parallel; i++)
            ids.Add(await SeedTaskAsync(FactoryTaskStatus.Queued));

        var results = await Task.WhenAll(ids.Select(id => sut.TryClaimRunSlotAsync(id, Guid.NewGuid())));

        var winners = results.Count(c => c == RunSlotClaim.Claimed);
        Assert.Equal(cap, winners);

        // DB state must agree with returned booleans.
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "SELECT COUNT(*) FROM tasks WHERE status='Running' AND source_run_id IS NULL AND id = ANY(@ids)";
        cmd.Parameters.AddWithValue("ids", ids.ToArray());
        var running = (long)(await cmd.ExecuteScalarAsync())!;
        Assert.Equal(cap, (int)running);
    }
}
