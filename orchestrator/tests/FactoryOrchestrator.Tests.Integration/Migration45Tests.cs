using Dapper;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class Migration45Tests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    [Theory]
    [InlineData("triggers")]
    [InlineData("trigger_firings")]
    [InlineData("webhook_event_receipts")]
    public async Task Migration45_CreatesTheAttachmentTables(string table)
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var exists = await conn.ExecuteScalarAsync<bool>(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_name = @table)", new { table });
        Assert.True(exists);
    }

    // Cancelling a Loop mid-cycle strands branches and PRs, so the schema must refuse it.
    [Fact]
    public async Task Migration45_RefusesCancelInProgress()
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var name = $"m45-{Guid.NewGuid():N}";
        await fx.SeedProjectAsync(name);
        var projectId = await conn.ExecuteScalarAsync<Guid>("SELECT id FROM projects WHERE name = @name", new { name });
        var insert = () => conn.ExecuteAsync("""
            INSERT INTO triggers (id, project_id, name, loop_ref, repo, bindings, firing, state, approval, concurrency)
            VALUES (gen_random_uuid(), @projectId, 't', 'l@1', 'me/app', '{}', '{"kind":"manual"}', 'active', 'none', 'cancel_in_progress')
            """, new { projectId });
        var refused = await Assert.ThrowsAsync<PostgresException>(insert);
        Assert.Equal(PostgresErrorCodes.CheckViolation, refused.SqlState);
    }
}
