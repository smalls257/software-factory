using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public class ActivityLogger(NpgsqlDataSource dataSource) : IActivityLogger
{
    private NpgsqlConnection Connect() => dataSource.CreateConnection();

    public async Task LogAsync(Guid projectId, string level, string? agentRole, string message, CancellationToken ct = default)
    {
        await using var conn = Connect();
        await conn.ExecuteAsync("""
            INSERT INTO project_activity (id, project_id, level, agent_role, message, created_at)
            VALUES (@id, @projectId, @level, @agentRole, @message, now())
            """, new { id = Guid.NewGuid(), projectId, level, agentRole, message });
    }

    public async Task<IReadOnlyList<ActivityEntry>> ListAsync(Guid projectId, int limit = 200, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var rows = await conn.QueryAsync<ActivityEntry>("""
            SELECT id, project_id AS ProjectId, level, agent_role AS AgentRole, message, created_at AS CreatedAt
            FROM project_activity
            WHERE project_id = @projectId
            ORDER BY created_at DESC
            LIMIT @limit
            """, new { projectId, limit });
        return rows.ToList();
    }
}
