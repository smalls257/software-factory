using Dapper;
using FactoryOrchestrator.Infrastructure.Persistence;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

public class Migration59AttentionRunBackfillTests(PostgresFixture fx) : IClassFixture<PostgresFixture>
{
    private static readonly Guid EmptyId = Guid.Empty;

    [Fact]
    public async Task Backfill_AttachesToTheRunWhoseWindowContainsTheItem_AndLeavesAmbiguousAndUnmatchedRows()
    {
        await using var conn = new NpgsqlConnection(fx.ConnectionString);
        var taskId = await SeedTaskAsync(conn);
        var first = await SeedRunAsync(conn, taskId, "2026-01-01 10:00", "2026-01-01 11:00");
        var second = await SeedRunAsync(conn, taskId, "2026-01-01 12:00", "2026-01-01 13:00");
        var inSecond = await SeedAttentionAsync(conn, taskId, "2026-01-01 12:30+00");
        var inGap = await SeedAttentionAsync(conn, taskId, "2026-01-01 11:30+00");

        await conn.ExecuteAsync(Migrations.BackfillAttentionRunIdsSql);

        Assert.Equal(second, await RunIdOfAsync(conn, inSecond));
        Assert.Equal(EmptyId, await RunIdOfAsync(conn, inGap));
        Assert.NotEqual(first, await RunIdOfAsync(conn, inSecond));
    }

    private static async Task<Guid> SeedTaskAsync(NpgsqlConnection conn)
    {
        var id = Guid.NewGuid();
        await conn.ExecuteAsync(
            "INSERT INTO tasks (id, title, repo) VALUES (@id, 't', 'o/r')", new { id });
        return id;
    }

    private static async Task<Guid> SeedRunAsync(NpgsqlConnection conn, Guid taskId, string start, string end)
    {
        var id = Guid.NewGuid();
        await conn.ExecuteAsync(
            "INSERT INTO runs (id, task_id, started_at, completed_at) VALUES (@id, @taskId, @s::timestamp, @e::timestamp)",
            new { id, taskId, s = start, e = end });
        return id;
    }

    private static async Task<Guid> SeedAttentionAsync(NpgsqlConnection conn, Guid taskId, string createdAt)
    {
        var id = Guid.NewGuid();
        await conn.ExecuteAsync("""
            INSERT INTO attention_items (id, run_id, task_id, node, event_type, message, created_at)
            VALUES (@id, @empty, @taskId, 'ask_for_help', 'attention_raised', 'm', @createdAt::timestamptz)
            """, new { id, empty = EmptyId, taskId, createdAt });
        return id;
    }

    private static Task<Guid> RunIdOfAsync(NpgsqlConnection conn, Guid id) =>
        conn.QuerySingleAsync<Guid>("SELECT run_id FROM attention_items WHERE id = @id", new { id });
}
