using Dapper;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class Migration46Tests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    // The orphan sweep's release must be reversible: the mark tells a late run's creation
    // that the task's Failed status was a guess, not an outcome.
    [Fact]
    public async Task Migration46_AddsANullableOrphanReleasedAtToTasks()
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var column = await conn.QuerySingleOrDefaultAsync<(string DataType, string IsNullable)>("""
            SELECT data_type, is_nullable FROM information_schema.columns
            WHERE table_name = 'tasks' AND column_name = 'orphan_released_at'
            """);
        Assert.Equal(("timestamp without time zone", "YES"), column);
    }
}
