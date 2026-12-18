using Dapper;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public sealed class Migration44Tests : IClassFixture<PostgresFixture>
{
    private readonly PostgresFixture _fixture;

    public Migration44Tests(PostgresFixture fixture) => _fixture = fixture;

    [Fact]
    public async Task Migration44_CreatesRunCyclesTable()
    {
        await using var conn = new NpgsqlConnection(_fixture.ConnectionString);
        await conn.OpenAsync();

        var columns = (await conn.QueryAsync<string>(
            """
            SELECT column_name FROM information_schema.columns
             WHERE table_name = 'run_cycles'
            """)).ToHashSet();

        Assert.Contains("id", columns);
        Assert.Contains("run_id", columns);
        Assert.Contains("cycle_number", columns);
        Assert.Contains("status", columns);
        Assert.Contains("termination_reason", columns);
        Assert.Contains("error", columns);
        Assert.Contains("terminal_node", columns);
        Assert.Contains("convergence_metric", columns);
        Assert.Contains("convergence_value", columns);
        Assert.Contains("dropped_events", columns);
        Assert.Contains("started_at", columns);
        Assert.Contains("completed_at", columns);
    }

    // The unique key is what makes the write idempotent under Temporal replay.
    // Without it a retried activity silently doubles a cycle, and the count an
    // operator reads is wrong in the direction that looks like more work happened.
    [Fact]
    public async Task Migration44_RunCyclesAreUniquePerRunAndCycleNumber()
    {
        await using var conn = new NpgsqlConnection(_fixture.ConnectionString);
        await conn.OpenAsync();

        var hasUnique = await conn.ExecuteScalarAsync<bool>(
            """
            SELECT EXISTS (
                SELECT 1 FROM pg_indexes
                 WHERE tablename = 'run_cycles'
                   AND indexdef LIKE '%UNIQUE%'
                   AND indexdef LIKE '%run_id%'
                   AND indexdef LIKE '%cycle_number%')
            """);
        Assert.True(hasUnique, "run_cycles needs a UNIQUE (run_id, cycle_number) index for replay-safe upserts");
    }

    // NULL is the compiled path, which has no cycles. A DEFAULT 0 would assert
    // "this step belonged to cycle 0" about every historical row, which is a
    // fact nobody measured -- the same reasoning migrations 42 and 43 record.
    [Fact]
    public async Task Migration44_AddsNullableCycleNumberToRunSteps()
    {
        await using var conn = new NpgsqlConnection(_fixture.ConnectionString);
        await conn.OpenAsync();

        var row = await conn.QuerySingleOrDefaultAsync<(string IsNullable, string? Default)>(
            """
            SELECT is_nullable AS "IsNullable", column_default AS "Default"
              FROM information_schema.columns
             WHERE table_name = 'run_steps' AND column_name = 'cycle_number'
            """);

        Assert.Equal("YES", row.IsNullable);
        Assert.Null(row.Default);
    }
}
