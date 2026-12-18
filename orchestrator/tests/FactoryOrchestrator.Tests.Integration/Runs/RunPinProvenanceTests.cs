using Dapper;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration.Runs;

public class RunPinProvenanceTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    static RunPinProvenanceTests()
    {
        DapperSetup.Configure();
        DefaultTypeMap.MatchNamesWithUnderscores = true;
    }

    [Fact]
    public async Task Create_round_trips_pin_provenance()
    {
        await using var dataSource = NpgsqlDataSource.Create(fx.ConnectionString);
        var repo = new RunRepository(dataSource);
        var taskId = await SeedTaskAsync();
        var pinId = Guid.NewGuid();

        var runId = await TestRunSeed.InsertRunAsync(fx.ConnectionString, taskId, pinId, "c0d2ca6e");

        var read = await repo.GetByIdAsync(runId);
        Assert.Equal(pinId, read.Value.PinId);
        Assert.Equal("c0d2ca6e", read.Value.PinContentHash);
    }

    [Fact]
    public async Task Run_without_a_pin_reads_back_null_not_empty()
    {
        // A run predating composition-core has no pin. Null and "" are different
        // facts: "" would claim a pin whose hash is the empty string.
        await using var dataSource = NpgsqlDataSource.Create(fx.ConnectionString);
        var repo = new RunRepository(dataSource);
        var taskId = await SeedTaskAsync();

        var runId = await TestRunSeed.InsertRunAsync(fx.ConnectionString, taskId);

        var read = await repo.GetByIdAsync(runId);
        Assert.Null(read.Value.PinId);
        Assert.Null(read.Value.PinContentHash);
    }

    private async Task<Guid> SeedTaskAsync()
    {
        var taskId = Guid.NewGuid();
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        await conn.OpenAsync();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = """
            INSERT INTO tasks (id, title, description, repo, loop_ref, status, created_at, updated_at)
            VALUES (@id, 'pin-provenance test', 'pin-provenance test', 'org/x', 'sf-acceptance@4', 'Running', now(), now())
            """;
        cmd.Parameters.AddWithValue("id", taskId);
        await cmd.ExecuteNonQueryAsync();
        return taskId;
    }
}
