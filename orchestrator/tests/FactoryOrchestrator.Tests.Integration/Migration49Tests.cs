using Dapper;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

// Migration 49 marks a Trigger firing's task, so every requeue path can refuse it: the firing row
// itself is no marker, since a deleted Trigger's firings cascade away while the task remains.
public class Migration49Tests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    [Fact]
    public async Task Migration49_AddsANullableTriggerFiringIdToTasks()
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var column = await conn.QuerySingleOrDefaultAsync<(string DataType, string IsNullable)>("""
            SELECT data_type, is_nullable FROM information_schema.columns
            WHERE table_name = 'tasks' AND column_name = 'trigger_firing_id'
            """);
        Assert.Equal(("uuid", "YES"), column);
    }
}
