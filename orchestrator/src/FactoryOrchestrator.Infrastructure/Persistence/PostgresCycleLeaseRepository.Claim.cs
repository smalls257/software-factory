using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public sealed partial class PostgresCycleLeaseRepository
{
    private sealed class LeasedRow
    {
        public Guid RunId { get; set; }
        public int CycleNumber { get; set; }
        public Guid LeaseToken { get; set; }
        public DateTime LeaseExpiresAt { get; set; }
        public string? CurrentNodeId { get; set; }
        public string StateJson { get; set; } = "{}";
        public string CarryJson { get; set; } = "{}";
    }

    private sealed class TaskRow
    {
        public Guid TaskId { get; set; }
        public Guid PinId { get; set; }
        public string Repo { get; set; } = "";
        public string? RepoUrl { get; set; }
        public string? SourceBranch { get; set; }
        public Guid? ProjectId { get; set; }
        public string Description { get; set; } = "";
        public int? GithubIssueNumber { get; set; }
        public string? JiraIssueKey { get; set; }
    }

    // SKIP LOCKED: concurrent workers each take a different cycle instead of queueing behind one
    // another, and a cancelled run's cycle (status no longer 'queued') is never handed out.
    private static Task<LeasedRow?> LeaseOldestQueuedAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, string workerId, CancellationToken ct) =>
        conn.QuerySingleOrDefaultAsync<LeasedRow>(new CommandDefinition(
            """
            WITH next AS (
                SELECT rc.run_id, rc.cycle_number FROM run_cycles rc JOIN runs r ON r.id = rc.run_id
                 WHERE rc.status = 'queued' AND r.status IN ('queued', 'running') AND r.pin_id IS NOT NULL
                 ORDER BY rc.started_at, rc.cycle_number
                 LIMIT 1
                 FOR UPDATE OF rc SKIP LOCKED)
            UPDATE run_cycles c
               SET status = 'running', lease_owner = @workerId, lease_token = gen_random_uuid(),
                   lease_expires_at = now() + make_interval(secs => @leaseSeconds)
              FROM next WHERE c.run_id = next.run_id AND c.cycle_number = next.cycle_number
            RETURNING c.run_id AS RunId, c.cycle_number AS CycleNumber, c.lease_token AS LeaseToken,
                      c.lease_expires_at AS LeaseExpiresAt, c.current_node_id AS CurrentNodeId,
                      COALESCE(c.state_json::text, '{}') AS StateJson, c.carry_json::text AS CarryJson
            """, new { workerId, leaseSeconds = LeaseSeconds }, tx, cancellationToken: ct));

    private static async Task<CycleClaim> DescribeClaimAsync(
        NpgsqlConnection conn, NpgsqlTransaction tx, LeasedRow leased, CancellationToken ct)
    {
        await SetRunStatusAsync(conn, tx, leased.RunId, RunStatus.Running, ct);
        var task = await conn.QuerySingleAsync<TaskRow>(new CommandDefinition(
            """
            SELECT r.task_id AS TaskId, r.pin_id AS PinId, t.repo AS Repo, t.repo_url AS RepoUrl, t.source_branch AS SourceBranch,
                   t.project_id AS ProjectId, t.description AS Description, t.github_issue_number AS GithubIssueNumber,
                   t.jira_issue_key AS JiraIssueKey
              FROM runs r JOIN tasks t ON t.id = r.task_id WHERE r.id = @RunId
            """, new { leased.RunId }, tx, cancellationToken: ct));
        return new CycleClaim(
            leased.RunId, leased.CycleNumber, leased.LeaseToken, leased.LeaseExpiresAt, task.TaskId, task.PinId,
            leased.CurrentNodeId, leased.StateJson, leased.CarryJson, task.Repo, task.RepoUrl, task.SourceBranch,
            task.ProjectId, task.Description, task.GithubIssueNumber, task.JiraIssueKey);
    }
}
