using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public class AttentionRepository(NpgsqlDataSource dataSource) : IAttentionRepository
{
    public async Task<AttentionItem> CreateAsync(AttentionItem item, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        var sql = """
            INSERT INTO attention_items (id, run_id, task_id, node, event_type, message, metadata)
            VALUES (@Id, @RunId, @TaskId, @Node, @EventType, @Message, @Metadata::jsonb)
            RETURNING *
            """;
        return await conn.QuerySingleAsync<AttentionItem>(sql, item);
    }

    public async Task<IReadOnlyList<AttentionItem>> ListAsync(
        bool? resolved = null,
        string? eventType = null,
        Guid? taskId = null,
        int limit = 50,
        CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        var sql = "SELECT * FROM attention_items WHERE 1=1";
        var parameters = new DynamicParameters();

        if (resolved.HasValue)
        {
            sql += " AND resolved = @Resolved";
            parameters.Add("Resolved", resolved.Value);
        }
        if (eventType is not null)
        {
            sql += " AND event_type = @EventType";
            parameters.Add("EventType", eventType);
        }
        if (taskId.HasValue)
        {
            sql += " AND task_id = @TaskId";
            parameters.Add("TaskId", taskId.Value);
        }

        sql += " ORDER BY created_at DESC LIMIT @Limit";
        parameters.Add("Limit", limit);

        var results = await conn.QueryAsync<AttentionItem>(sql, parameters);
        return results.ToList().AsReadOnly();
    }

    public async Task ResolveAsync(Guid id, string? resolvedBy = null, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.ExecuteAsync(
            "UPDATE attention_items SET resolved = TRUE, resolved_at = now(), resolved_by = @ResolvedBy WHERE id = @Id",
            new { Id = id, ResolvedBy = resolvedBy });
    }

    public async Task ResolveByRunAndTypeAsync(
        Guid runId, string eventType, string? resolvedBy = null, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.ExecuteAsync(
            """
            UPDATE attention_items
            SET resolved = TRUE, resolved_at = now(), resolved_by = @ResolvedBy
            WHERE run_id = @RunId AND event_type = @EventType AND resolved = FALSE
            """,
            new { RunId = runId, EventType = eventType, ResolvedBy = resolvedBy });
    }

    public async Task<int> UnresolvedCountAsync(CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        return await conn.ExecuteScalarAsync<int>(
            "SELECT COUNT(*) FROM attention_items WHERE resolved = FALSE");
    }
}
