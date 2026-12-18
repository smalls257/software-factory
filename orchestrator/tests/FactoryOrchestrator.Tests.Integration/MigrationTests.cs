using Dapper;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class SchemaMigrationTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    [Fact]
    public async Task ChatFlowMigration_DropsRetiredProjectColumnsAndMemoryTable()
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        await conn.OpenAsync();

        var retiredColumns = await conn.ExecuteScalarAsync<int>(
            """
            SELECT count(*) FROM information_schema.columns
             WHERE table_name = 'projects'
               AND column_name IN ('phase', 'pending_phase', 'intake_surface')
            """);
        var memoryTable = await conn.ExecuteScalarAsync<string?>("SELECT to_regclass('agent_memory')::text");

        Assert.Equal(0, retiredColumns);
        Assert.Null(memoryTable);
    }

    [Fact]
    public async Task Migration30_AddsPoolSettingsColumns()
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        await conn.OpenAsync();

        var poolCap = await conn.ExecuteScalarAsync<int?>(
            """
            SELECT column_default::int
              FROM information_schema.columns
             WHERE table_name = 'projects' AND column_name = 'pi_pool_cap'
            """);
        // 5: baseline for single-project teams — enough concurrent roles without
        // overwhelming the pi subprocess limit.
        Assert.Equal(5, poolCap);

        var idleTimeout = await conn.ExecuteScalarAsync<int?>(
            """
            SELECT column_default::int
              FROM information_schema.columns
             WHERE table_name = 'projects' AND column_name = 'pi_idle_timeout_min'
            """);
        // 30 minutes: long enough for a grill session, short enough to free
        // the pipe before memory pressure builds up.
        Assert.Equal(30, idleTimeout);
    }

    [Fact]
    public async Task Migration63_DropsConversationTurns()
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        await conn.OpenAsync();

        var leftover = await conn.ExecuteScalarAsync<int>(
            "SELECT COUNT(*) FROM pg_class WHERE relname IN ('conversation_turns', 'conversation_turns_default')");
        Assert.Equal(0, leftover);
    }
}
