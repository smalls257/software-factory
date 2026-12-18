using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public class QualityRepository(NpgsqlDataSource dataSource) : IQualityRepository
{
    public async Task<QualitySnapshot> CreateAsync(QualitySnapshot snapshot, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        var sql = """
            INSERT INTO quality_snapshots
                (id, run_id, task_id, project_id, repo, overall_score, avg_complexity,
                 max_complexity, maintainability_index, total_violations, violations, files_analyzed)
            VALUES
                (@Id, @RunId, @TaskId, @ProjectId, @Repo, @OverallScore, @AvgComplexity,
                 @MaxComplexity, @MaintainabilityIndex, @TotalViolations, @Violations::jsonb, @FilesAnalyzed)
            RETURNING *
            """;
        return await conn.QuerySingleAsync<QualitySnapshot>(sql, snapshot);
    }

    public async Task<IReadOnlyList<QualitySnapshot>> ListByProjectAsync(
        Guid projectId, int limit = 20, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        var results = await conn.QueryAsync<QualitySnapshot>(
            "SELECT * FROM quality_snapshots WHERE project_id = @ProjectId ORDER BY created_at DESC LIMIT @Limit",
            new { ProjectId = projectId, Limit = limit });
        return results.ToList().AsReadOnly();
    }

    public async Task<IReadOnlyList<QualitySnapshot>> ListByRepoAsync(
        string repo, int limit = 20, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        var results = await conn.QueryAsync<QualitySnapshot>(
            "SELECT * FROM quality_snapshots WHERE repo = @Repo ORDER BY created_at DESC LIMIT @Limit",
            new { Repo = repo, Limit = limit });
        return results.ToList().AsReadOnly();
    }
}
