using Dapper;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

// Migration 47 added tasks.submission_id; migration 48 generalises it into tasks.claim_id (set
// by every write into Running) and records the claim on each run row, so a release can be
// bound to the claim its run was made under.
public class Migration48Tests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    [Theory]
    [InlineData("tasks")]
    [InlineData("runs")]
    public async Task Migration48_AddsANullableClaimId(string table)
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var column = await conn.QuerySingleOrDefaultAsync<(string DataType, string IsNullable)>("""
            SELECT data_type, is_nullable FROM information_schema.columns
            WHERE table_name = @table AND column_name = 'claim_id'
            """, new { table });
        Assert.Equal(("uuid", "YES"), column);
    }

    [Fact]
    public async Task Migration48_RenamesSubmissionIdRatherThanKeepingTwoTokens()
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var stillThere = await conn.ExecuteScalarAsync<bool>("""
            SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'tasks' AND column_name = 'submission_id')
            """);
        Assert.False(stillThere);
    }
}
