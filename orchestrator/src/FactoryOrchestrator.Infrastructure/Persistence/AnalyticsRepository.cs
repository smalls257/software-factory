using Dapper;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public record RunStats(string Status, int Count);

public record OperationalMetrics(
    int TotalRunsToday,
    int TotalRunsLast7Days,
    double SuccessRateLast7Days,
    double AvgDurationSecondsLast7Days,
    int RetryCountLast7Days,
    int QueueDepth,
    int ActiveRuns,
    IReadOnlyList<DailyRunSummary> DailyBreakdown);

public record DailyRunSummary(
    DateOnly Date,
    int Total,
    int Completed,
    int Failed,
    double AvgDurationSeconds);

public class AnalyticsRepository(NpgsqlDataSource dataSource)
{
    // Cycle runs persist structured failures in failure_reason JSONB with error = NULL and
    // status = 'failed'; classifying only error IS NOT NULL miscounts failed runs as completed.
    public const string CompletedRunFilter =
        "status = 'completed' OR (completed_at IS NOT NULL AND error IS NULL AND failure_reason IS NULL AND status NOT IN ('failed', 'cancelled'))";

    public const string FailedRunFilter =
        "status = 'failed' OR error IS NOT NULL OR failure_reason IS NOT NULL";

    public async Task<IReadOnlyList<AgentInvocationStats>> GetAgentStatsAsync(int days, CancellationToken ct = default)
    {
        using var conn = dataSource.CreateConnection();
        var rows = await conn.QueryAsync(StepGroupsSql(days), new { days });
        return AgentStepStatsAggregator.Aggregate(rows.Select(ToStepGroupRow));
    }

    private static string StepGroupsSql(int days) => $@"
        SELECT rs.node_name, rs.status AS step_status, t.created_by,
               (t.trigger_firing_id IS NOT NULL) AS has_firing, COUNT(*) AS cnt
        FROM run_steps rs
        JOIN runs r ON r.id = rs.run_id
        JOIN tasks t ON t.id = r.task_id
        {(days > 0 ? "WHERE rs.started_at > now() - (INTERVAL '1 day' * @days)" : "")}
        GROUP BY rs.node_name, rs.status, t.created_by, (t.trigger_firing_id IS NOT NULL)";

    private static StepGroupRow ToStepGroupRow(dynamic row) => new(
        (string)row.node_name, (string)row.step_status, (string?)row.created_by,
        (bool)row.has_firing, (int)(long)row.cnt);

    public async Task<IReadOnlyList<RunStats>> GetRunStatsAsync(int days, CancellationToken ct = default)
    {
        using var conn = dataSource.CreateConnection();
        var sql = days > 0
            ? "SELECT status, COUNT(*) AS cnt FROM runs WHERE started_at > now() - (INTERVAL '1 day' * @days) GROUP BY status"
            : "SELECT status, COUNT(*) AS cnt FROM runs GROUP BY status";

        var rows = await conn.QueryAsync(sql, new { days });
        return rows.Select(r => new RunStats((string)r.status, (int)(long)r.cnt)).ToList();
    }

    public async Task<OperationalMetrics> GetOperationalMetricsAsync(CancellationToken ct = default)
    {
        using var conn = dataSource.CreateConnection();

        // Today's runs
        var todayCount = await conn.ExecuteScalarAsync<int>(
            "SELECT COUNT(*) FROM runs WHERE started_at >= CURRENT_DATE");

        // Last 7 days aggregates
        const string aggSql = $"""
            SELECT
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE {CompletedRunFilter}) AS completed,
                COUNT(*) FILTER (WHERE {FailedRunFilter}) AS failed,
                COALESCE(AVG(EXTRACT(EPOCH FROM (completed_at - started_at)))
                    FILTER (WHERE completed_at IS NOT NULL), 0) AS avg_duration_secs,
                COALESCE(SUM(attempt - 1), 0) AS retry_count
            FROM runs
            WHERE started_at > now() - INTERVAL '7 days'
            """;

        var agg = await conn.QuerySingleAsync(aggSql);
        int total7 = (int)(long)agg.total;
        int completed7 = (int)(long)agg.completed;
        int failed7 = (int)(long)agg.failed;
        double avgDuration = (double)agg.avg_duration_secs;
        int retries = (int)(long)agg.retry_count;
        double successRate = total7 > 0 ? (double)completed7 / total7 : 0.0;

        // Queue + active
        var queueDepth = await conn.ExecuteScalarAsync<int>(
            "SELECT COUNT(*) FROM tasks WHERE status = 'Queued'");
        var activeRuns = await conn.ExecuteScalarAsync<int>(
            "SELECT COUNT(*) FROM runs WHERE completed_at IS NULL");

        // Daily breakdown (last 7 days)
        const string dailySql = $"""
            SELECT
                started_at::date AS day,
                COUNT(*) AS total,
                COUNT(*) FILTER (WHERE {CompletedRunFilter}) AS completed,
                COUNT(*) FILTER (WHERE {FailedRunFilter}) AS failed,
                COALESCE(AVG(EXTRACT(EPOCH FROM (completed_at - started_at)))
                    FILTER (WHERE completed_at IS NOT NULL), 0) AS avg_duration_secs
            FROM runs
            WHERE started_at > now() - INTERVAL '7 days'
            GROUP BY started_at::date
            ORDER BY day DESC
            """;

        var dailyRows = await conn.QueryAsync(dailySql);
        var daily = dailyRows.Select(r => new DailyRunSummary(
            (DateOnly)r.day,
            (int)(long)r.total,
            (int)(long)r.completed,
            (int)(long)r.failed,
            r.avg_duration_secs is null ? 0.0 : (double)r.avg_duration_secs
        )).ToList();

        return new OperationalMetrics(
            todayCount, total7, successRate, avgDuration, retries,
            queueDepth, activeRuns, daily);
    }
}
