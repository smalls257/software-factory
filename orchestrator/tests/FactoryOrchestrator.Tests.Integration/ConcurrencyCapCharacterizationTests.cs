using CSharpFunctionalExtensions;
using FactoryOrchestrator.Scheduler;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Integration;

public sealed class ConcurrencyCapCharacterizationTests(PostgresFixture pg) : IClassFixture<PostgresFixture>, IAsyncLifetime
{
    private readonly List<Guid> _seededIds = [];

    public Task InitializeAsync() => Task.CompletedTask;

    public async Task DisposeAsync()
    {
        if (_seededIds.Count == 0) return;
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = """
            UPDATE tasks SET source_run_id = NULL WHERE id = ANY(@ids);
            DELETE FROM runs WHERE task_id = ANY(@ids);
            DELETE FROM tasks WHERE id = ANY(@ids)
            """;
        cmd.Parameters.AddWithValue("ids", _seededIds.ToArray());
        await cmd.ExecuteNonQueryAsync();
    }

    [Fact]
    public async Task Scheduler_AcrossManyCycles_NeverExceedsCap()
    {
        const int cap = 2;
        const int totalTasks = 6;

        var tasks = new List<FactoryTask>();
        await using (var conn = pg.DataSource.OpenConnection())
        {
            for (var i = 0; i < totalTasks; i++)
            {
                var id = Guid.NewGuid();
                await using var cmd = conn.CreateCommand();
                cmd.CommandText = """
                    INSERT INTO tasks (id, title, description, repo, loop_ref, priority, status,
                                       created_at, updated_at, created_by)
                    VALUES (@id, 't', 'd', 'r', 'sf-acceptance@4', 1, 'Queued', now(), now(), 'test')
                    """;
                cmd.Parameters.AddWithValue("id", id);
                await cmd.ExecuteNonQueryAsync();
                _seededIds.Add(id);
                tasks.Add(new FactoryTask { Id = id, Status = FactoryTaskStatus.Queued, Repo = "r", LoopRef = "sf-acceptance@4", Title = "t" });
            }
        }

        var queue = new TaskQueue(
            pg.DataSource,
            Options.Create(new SchedulerOptions { MaxConcurrency = cap }),
            NullLogger<TaskQueue>.Instance);

        var queryMock = Substitute.For<ITaskQueueQuery>();
        queryMock.GetQueuedUnblockedAsync(default).ReturnsForAnyArgs(tasks);

        var starter = Substitute.For<ITaskRunStarter>();
        starter.StartAsync(Arg.Any<FactoryTask>(), Arg.Any<CancellationToken>())
               .Returns(_ => Result.Success<Guid, RunStartFailure>(Guid.NewGuid()));

        var sut = new SchedulerService(
            queryMock, queue, starter,
            Options.Create(new SchedulerOptions { MaxConcurrency = cap, PollingIntervalSeconds = 999 }),
            NullLogger<SchedulerService>.Instance);

        // First cycle: should fill cap (2 tasks Running, 4 still Queued)
        await sut.RunCycleAsync(default);

        var running = await CountRunningAsync();
        Assert.Equal(cap, running);

        // Simulate one task completing — releases a slot
        await queue.ReleaseAsync(_seededIds[0], FactoryTaskStatus.Completed);

        // Update mock to return remaining queued tasks only
        queryMock.GetQueuedUnblockedAsync(default).ReturnsForAnyArgs(tasks.Skip(2).ToList());

        // Second cycle: cap should refill to 2 again
        await sut.RunCycleAsync(default);

        running = await CountRunningAsync();
        Assert.Equal(cap, running);
    }

    [Fact]
    public async Task Scheduler_FailingStarter_NeverLeavesTaskRunning()
    {
        const int cap = 2;
        var id = Guid.NewGuid();
        await using (var conn = pg.DataSource.OpenConnection())
        {
            await using var cmd = conn.CreateCommand();
            cmd.CommandText = """
                INSERT INTO tasks (id, title, description, repo, loop_ref, priority, status,
                                   created_at, updated_at, created_by)
                VALUES (@id, 't', 'd', 'r', NULL, 1, 'Queued', now(), now(), 'test')
                """;
            cmd.Parameters.AddWithValue("id", id);
            await cmd.ExecuteNonQueryAsync();
        }
        _seededIds.Add(id);
        var task = new FactoryTask { Id = id, Status = FactoryTaskStatus.Queued, Repo = "r", LoopRef = null, Title = "t" };

        var queue = new TaskQueue(
            pg.DataSource,
            Options.Create(new SchedulerOptions { MaxConcurrency = cap }),
            NullLogger<TaskQueue>.Instance);

        var queryMock = Substitute.For<ITaskQueueQuery>();
        queryMock.GetQueuedUnblockedAsync(default).ReturnsForAnyArgs(new[] { task });

        var starter = Substitute.For<ITaskRunStarter>();
        starter.StartAsync(Arg.Any<FactoryTask>(), Arg.Any<CancellationToken>())
               .Returns(Result.Failure<Guid, RunStartFailure>(new(RunStartError.NoLoopRef, "missing loop_ref")));

        var sut = new SchedulerService(
            queryMock, queue, starter,
            Options.Create(new SchedulerOptions { MaxConcurrency = cap, PollingIntervalSeconds = 999 }),
            NullLogger<SchedulerService>.Instance);

        await sut.RunCycleAsync(default);

        await using var conn2 = pg.DataSource.OpenConnection();
        await using var readCmd = conn2.CreateCommand();
        readCmd.CommandText = "SELECT status, failure_reason FROM tasks WHERE id=@id";
        readCmd.Parameters.AddWithValue("id", id);
        await using var reader = await readCmd.ExecuteReaderAsync();
        Assert.True(await reader.ReadAsync());

        // A task with no loop ref can never start, so it ends Failed with the reason
        // on the row rather than cycling through Queued forever — and never Running.
        Assert.Equal("Failed", reader.GetString(0));
        Assert.Contains("missing loop_ref", reader.GetString(1));
    }

    private async Task<int> CountRunningAsync()
    {
        await using var conn = pg.DataSource.OpenConnection();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "SELECT COUNT(*) FROM tasks WHERE status='Running' AND source_run_id IS NULL AND id = ANY(@ids)";
        cmd.Parameters.AddWithValue("ids", _seededIds.ToArray());
        return (int)(long)(await cmd.ExecuteScalarAsync())!;
    }
}
