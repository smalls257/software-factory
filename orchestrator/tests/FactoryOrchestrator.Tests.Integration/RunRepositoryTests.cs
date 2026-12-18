using Dapper;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class RunRepositoryTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    static RunRepositoryTests()
    {
        DapperSetup.Configure();
        DefaultTypeMap.MatchNamesWithUnderscores = true;
    }

    // The Trigger tier's run lookup polls through ListAsync from activities with a deadline;
    // a cancelled caller must stop the query, not wait it out.
    [Fact]
    public async Task ListAsync_WithACancelledToken_DoesNotRunTheQuery()
    {
        await using var dataSource = NpgsqlDataSource.Create(fx.ConnectionString);
        var repo = new RunRepository(dataSource);

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => repo.ListAsync(Guid.NewGuid(), new CancellationToken(canceled: true)));
    }

    private async Task<Guid> SeedTaskAsync()
    {
        var taskId = Guid.NewGuid();
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        await conn.OpenAsync();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = """
            INSERT INTO tasks (id, title, description, repo, loop_ref, status, created_at, updated_at)
            VALUES (@id, 'carry-forward test', 'carry-forward test', 'org/x', 'sf-acceptance@4', 'Running', now(), now())
            """;
        cmd.Parameters.AddWithValue("id", taskId);
        await cmd.ExecuteNonQueryAsync();
        return taskId;
    }

    private RunRepository NewRepository() => new(NpgsqlDataSource.Create(fx.ConnectionString));

    private async Task<Guid> CreateRunAsync()
    {
        var taskId = await SeedTaskAsync();
        await using var ds = NpgsqlDataSource.Create(fx.ConnectionString);
        return await TestRunSeed.InsertRunAsync(ds, taskId);
    }

    [Fact]
    public async Task UpsertCycleAsync_IsIdempotentOnRunAndCycleNumber()
    {
        var runId = await CreateRunAsync();
        var repo = NewRepository();
        await using var ds = NpgsqlDataSource.Create(fx.ConnectionString);

        await TestRunSeed.UpsertCycleAsync(ds, new RunCycle(
            runId, 0, "ok", "max_cycles_reached", null, "pr", "lines_changed", 12.0, 0,
            new DateTime(2026, 9, 7, 12, 0, 0, DateTimeKind.Utc), null,
            null, "{}", "[]", null, null, null, 0));
        await TestRunSeed.UpsertCycleAsync(ds, new RunCycle(
            runId, 0, "ok", "converged:lines_changed", null, "pr", "lines_changed", 3.0, 2,
            new DateTime(2026, 9, 7, 12, 0, 0, DateTimeKind.Utc),
            new DateTime(2026, 9, 7, 12, 5, 0, DateTimeKind.Utc),
            null, "{}", "[]", null, null, null, 0));

        var cycles = await repo.GetCyclesAsync(runId);
        var only = Assert.Single(cycles);
        Assert.Equal("converged:lines_changed", only.TerminationReason);
        Assert.Equal(3.0, only.ConvergenceValue);
        Assert.Equal(2, only.DroppedEvents);
        Assert.NotNull(only.CompletedAt);
    }

    [Fact]
    public async Task GetCyclesAsync_ReturnsEveryCycleInOrder()
    {
        var runId = await CreateRunAsync();
        var repo = NewRepository();
        await using var ds = NpgsqlDataSource.Create(fx.ConnectionString);
        var start = new DateTime(2026, 9, 7, 12, 0, 0, DateTimeKind.Utc);

        foreach (var n in new[] { 2, 0, 1 })
            await TestRunSeed.UpsertCycleAsync(ds, new RunCycle(
                runId, n, "ok", "max_cycles_reached", null, "pr", null, null, 0, start, start,
                null, "{}", "[]", null, null, null, 0));

        var cycles = await repo.GetCyclesAsync(runId);
        Assert.Equal(new[] { 0, 1, 2 }, cycles.Select(c => c.CycleNumber).ToArray());
    }

    [Fact]
    public async Task UpsertCycleAsync_KeepsFailureProseOutOfTheReasonToken()
    {
        var runId = await CreateRunAsync();
        var repo = NewRepository();
        await using var ds = NpgsqlDataSource.Create(fx.ConnectionString);
        const string prose = "Nothing to commit — coder produced no source changes.";

        await TestRunSeed.UpsertCycleAsync(ds, new RunCycle(
            runId, 0, "failed", "cycle_failed", prose, "coder", null, null, 0,
            new DateTime(2026, 9, 7, 12, 0, 0, DateTimeKind.Utc), null,
            null, "{}", "[]", null, null, null, 0));

        var only = Assert.Single(await repo.GetCyclesAsync(runId));
        Assert.Equal(prose, only.Error);
        Assert.Equal("cycle_failed", only.TerminationReason);
        Assert.DoesNotContain("Nothing to commit", only.TerminationReason);
    }

    // cycle_number is a structural dimension of a step, so it gets a column. The
    // tempting alternative -- burying it in the existing metadata jsonb -- would make
    // "which cycle did this run in" unqueryable without JSON extraction, and would
    // hide a dimension of the schema inside a blob.
    [Fact]
    public async Task AddStepAsync_PersistsCycleNumber()
    {
        var runId = await CreateRunAsync();
        var repo = NewRepository();

        var created = await repo.AddStepAsync(new RunStep
        {
            RunId = runId, NodeName = "coder", Status = "running", CycleNumber = 2,
        });

        var reread = await repo.GetStepAsync(created.Id);
        Assert.Equal(2, reread.Value.CycleNumber);
    }

    // The compiled path has no cycles at all. NULL is the honest value there, and a
    // silent default of 0 would assert a cycle that never existed.
    [Fact]
    public async Task AddStepAsync_LeavesCycleNumberNullWhenThePathHasNoCycles()
    {
        var runId = await CreateRunAsync();
        var repo = NewRepository();

        var created = await repo.AddStepAsync(new RunStep
        {
            RunId = runId, NodeName = "coder", Status = "running",
        });

        var reread = await repo.GetStepAsync(created.Id);
        Assert.Null(reread.Value.CycleNumber);
    }

    // RunStep.Output has existed on the model since the table was created and has
    // never had a writer: 0 of 256 rows carry it, on both execution paths. This is
    // an unbuilt feature, not a broken one.
    [Fact]
    public async Task UpdateStepAsync_PersistsOutput()
    {
        var runId = await CreateRunAsync();
        var repo = NewRepository();
        var created = await repo.AddStepAsync(new RunStep
        {
            RunId = runId, NodeName = "coder", Status = "running",
        });

        created.Status = "completed";
        created.Output = "DISTINCTIVE-STEP-OUTPUT-4c71";
        await repo.UpdateStepAsync(created);

        var reread = await repo.GetStepAsync(created.Id);
        Assert.Equal("DISTINCTIVE-STEP-OUTPUT-4c71", reread.Value.Output);
    }

    // COALESCE, matching how metadata is already handled: a later PATCH that carries
    // no output must not blank an output an earlier one recorded.
    [Fact]
    public async Task UpdateStepAsync_DoesNotBlankExistingOutputWhenNoneIsSupplied()
    {
        var runId = await CreateRunAsync();
        var repo = NewRepository();
        var created = await repo.AddStepAsync(new RunStep
        {
            RunId = runId, NodeName = "coder", Status = "running",
        });
        created.Output = "first";
        await repo.UpdateStepAsync(created);

        created.Output = null;
        created.Status = "completed";
        await repo.UpdateStepAsync(created);

        var reread = await repo.GetStepAsync(created.Id);
        Assert.Equal("first", reread.Value.Output);
    }
}
