using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class RunOutputRepositoryTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    [Fact]
    public async Task ChunksComeBackWithTheCycleThatProducedThem_AndOldRowsHaveNone()
    {
        await using var ds = NpgsqlDataSource.Create(fx.ConnectionString);
        var runId = await SeedRunAsync(ds);
        var repo = new RunOutputRepository(ds);

        await repo.AppendAsync(runId, new[]
        {
            new RunOutputChunk { Seq = 1, Content = "cycle two\n", Node = "coder", CycleNumber = 2 },
            new RunOutputChunk { Seq = 2, Content = "no cycle recorded\n", Node = "coder" },
        });

        var (chunks, _) = await repo.GetAfterAsync(runId, 0);
        Assert.Equal(new int?[] { 2, null }, chunks.Select(c => c.CycleNumber).ToArray());
    }

    [Fact]
    public async Task CountReportsEveryStoredChunk_SoTheViewerCanSayWhenItShowsFewer()
    {
        await using var ds = NpgsqlDataSource.Create(fx.ConnectionString);
        var runId = await SeedRunAsync(ds);
        var repo = new RunOutputRepository(ds);
        await repo.AppendAsync(runId, Enumerable.Range(1, 3).Select(i => new RunOutputChunk { Seq = i, Content = "x" }));

        Assert.Equal(3, await repo.CountAsync(runId));
    }

    private async Task<Guid> SeedRunAsync(NpgsqlDataSource ds)
    {
        var taskId = Guid.NewGuid();
        await using var cmd = ds.CreateCommand(
            "INSERT INTO tasks (id, title, description, repo, loop_ref, status, created_at, updated_at) " +
            "VALUES (@id, 't', 't', 'org/x', 'l@1', 'Running', now(), now())");
        cmd.Parameters.AddWithValue("id", taskId);
        await cmd.ExecuteNonQueryAsync();
        return await TestRunSeed.InsertRunAsync(ds, taskId);
    }
}
