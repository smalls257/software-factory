using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed class WorkerReadinessStore(NpgsqlDataSource dataSource, ILogger<WorkerReadinessStore> logger) : IWorkerReadinessStore
{
    // Worker ids default to hostname-pid, so every restart leaves a dead row behind; pruning on write
    // bounds the table without a sweeper.
    private static readonly TimeSpan RetainFor = TimeSpan.FromHours(24);

    public async Task UpsertAsync(WorkerSecretReadiness readiness, CancellationToken ct)
    {
        logger.LogDebug("Recording readiness of worker {WorkerId} ({Count} secret names)", readiness.WorkerId, readiness.SecretNames.Count);
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        await conn.ExecuteAsync(new CommandDefinition(UpsertSql, new
        {
            workerId = readiness.WorkerId, names = readiness.SecretNames.ToArray(), mode = readiness.GitHubMode,
            sources = readiness.Sources.ToArray(), at = readiness.ReportedAt,
            cutoff = readiness.ReportedAt - RetainFor,
        }, cancellationToken: ct));
    }

    public async Task<IReadOnlyList<WorkerSecretReadiness>> ListAsync(CancellationToken ct)
    {
        await using var conn = await dataSource.OpenConnectionAsync(ct);
        var rows = await conn.QueryAsync<Row>(new CommandDefinition(
            "SELECT worker_id AS WorkerId, secret_names AS SecretNames, github_mode AS GitHubMode, " +
            "sources AS Sources, reported_at AS ReportedAt FROM worker_secret_readiness ORDER BY worker_id", cancellationToken: ct));
        return rows.Select(r => new WorkerSecretReadiness(r.WorkerId, r.SecretNames, r.GitHubMode, r.Sources, new DateTimeOffset(DateTime.SpecifyKind(r.ReportedAt, DateTimeKind.Utc)))).ToList();
    }

    // Dapper materializes by property: Npgsql hands back DateTime for timestamptz, and records bind by constructor.
    private sealed class Row
    {
        public string WorkerId { get; set; } = "";
        public string[] SecretNames { get; set; } = [];
        public string? GitHubMode { get; set; }
        public string[] Sources { get; set; } = [];
        public DateTime ReportedAt { get; set; }
    }

    private const string UpsertSql = """
        DELETE FROM worker_secret_readiness WHERE reported_at < @cutoff AND worker_id <> @workerId;
        INSERT INTO worker_secret_readiness (worker_id, secret_names, github_mode, sources, reported_at)
        VALUES (@workerId, @names, @mode, @sources, @at)
        ON CONFLICT (worker_id) DO UPDATE SET secret_names = EXCLUDED.secret_names,
            github_mode = EXCLUDED.github_mode, sources = EXCLUDED.sources, reported_at = EXCLUDED.reported_at;
        """;
}
