using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public class TaskRepository(NpgsqlDataSource dataSource) : ITaskRepository, ITaskQueueQuery, ITaskDependencyGraph, ITaskProjectAssignment, ITaskLookup, ITaskClaim
{
    // jsonb is read as text so LoopParamsJson reaches the model as the exact JSON object the
    // caller bound, never a driver-specific JSON type.
    private const string TaskColumns = "t.*, t.loop_params_json::text AS LoopParamsJson";

    /// <summary>
    /// A Queued task is unblocked when every dependency is Completed. The scheduler's only gate
    /// on task ordering: a dependency that is Failed or Cancelled keeps its dependents out of the
    /// result (a Failed one fails them outright, see TaskQueue.CascadeFailureToDependentsSql).
    /// </summary>
    public const string QueuedUnblockedSql = $"""
        SELECT {TaskColumns}
        FROM tasks t
        WHERE t.status = 'Queued'
          AND NOT EXISTS (
              SELECT 1 FROM task_dependencies d
              JOIN tasks dep ON dep.id = d.depends_on
              WHERE d.task_id = t.id
                AND dep.status != 'Completed'
          )
        ORDER BY t.priority DESC, t.created_at ASC
        """;

    private NpgsqlConnection Connect() => dataSource.CreateConnection();

    public async Task<Maybe<FactoryTask>> GetByIdAsync(Guid id, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var result = await conn.QuerySingleOrDefaultAsync<FactoryTask>($"""
            SELECT {TaskColumns}, p.name AS ProjectName
            FROM tasks t
            LEFT JOIN projects p ON t.project_id = p.id
            WHERE t.id = @id
            """, new { id });
        return result is not null ? Maybe<FactoryTask>.From(result) : Maybe<FactoryTask>.None;
    }

    public async Task<IReadOnlyList<FactoryTask>> ListAsync(
        FactoryTaskStatus? status = null,
        string? repo = null,
        Guid? projectId = null,
        string? title = null,
        int? limit = null,
        int? offset = null,
        CancellationToken ct = default)
    {
        await using var conn = Connect();
        var sql = $"""
            SELECT {TaskColumns}, p.name AS ProjectName
            FROM tasks t
            LEFT JOIN projects p ON t.project_id = p.id
            WHERE 1=1
            """;
        var p = new DynamicParameters();

        if (status.HasValue)     { sql += " AND t.status = @status";         p.Add("status", status.Value.ToString()); }
        if (repo is not null)     { sql += " AND t.repo = @repo";             p.Add("repo", repo); }
        if (projectId.HasValue)   { sql += " AND t.project_id = @projectId"; p.Add("projectId", projectId.Value); }
        if (!string.IsNullOrWhiteSpace(title)) { sql += " AND t.title ILIKE @title"; p.Add("title", $"%{title}%"); }

        sql += " ORDER BY t.created_at DESC";

        if (limit.HasValue)      { sql += " LIMIT @limit";                   p.Add("limit", limit.Value); }
        if (offset.HasValue)     { sql += " OFFSET @offset";                 p.Add("offset", offset.Value); }

        var results = await conn.QueryAsync<FactoryTask>(sql, p);
        return results.ToList();
    }

    public async Task<IReadOnlyList<FactoryTask>> GetQueuedUnblockedAsync(CancellationToken ct = default)
    {
        await using var conn = Connect();
        var results = await conn.QueryAsync<FactoryTask>(QueuedUnblockedSql);
        return results.ToList();
    }

    public async Task<int> GetQueuedCountAsync(CancellationToken ct = default)
    {
        await using var conn = Connect();
        return await conn.ExecuteScalarAsync<int>(
            "SELECT COUNT(*) FROM tasks WHERE status = 'Queued'");
    }

    public async Task<FactoryTask> CreateAsync(FactoryTask task, CancellationToken ct = default)
    {
        task.Id = Guid.NewGuid();
        StampNew(task);

        await using var conn = Connect();
        task.TaskNumber = await ClaimTaskNumberAsync(conn, null, task.ProjectId);
        await conn.ExecuteAsync(InsertTaskSql, InsertTaskParams(task));

        return task;
    }

    public async Task<Result<FactoryTask, Guid>> PlanAsync(
        FactoryTask task, IReadOnlyList<Guid> dependsOn, TaskOrdering ordering, CancellationToken ct = default)
    {
        task.Id = Guid.NewGuid();
        StampNew(task);
        await using var conn = Connect();
        await conn.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        // An agent sends its whole plan as parallel calls. The lock makes each one see the ones before it.
        await conn.ExecuteAsync("SELECT pg_advisory_xact_lock(hashtextextended(@key, 0))",
            new { key = $"plan:{task.ProjectId}" }, tx);

        if (await FindOpenTaskForIssueAsync(conn, tx, task) is { } duplicate) return duplicate;

        Guid? previous = ordering == TaskOrdering.AfterOpenRepoTasks ? await FindLastOpenInRepoAsync(conn, tx, task) : null;
        task.TaskNumber = await ClaimTaskNumberAsync(conn, tx, task.ProjectId);
        await conn.ExecuteAsync(InsertTaskSql, InsertTaskParams(task), tx);
        await conn.ExecuteAsync(InsertDependencySql,
            dependsOn.Concat(previous is { } id ? [id] : []).Distinct().Select(depId => new { taskId = task.Id, depId }), tx);
        await tx.CommitAsync(ct);
        return task;
    }

    private const string OpenInSameRepoSql = """
        SELECT id FROM tasks
        WHERE project_id = @ProjectId AND lower(repo) = lower(@Repo) AND status IN ('Hold', 'Queued', 'Running')
        """;

    private static Task<Guid?> FindOpenTaskForIssueAsync(NpgsqlConnection conn, NpgsqlTransaction tx, FactoryTask task) =>
        conn.QueryFirstOrDefaultAsync<Guid?>(
            OpenInSameRepoSql + " AND github_issue_number = @GithubIssueNumber LIMIT 1",
            new { task.ProjectId, task.Repo, task.GithubIssueNumber }, tx);

    private static Task<Guid?> FindLastOpenInRepoAsync(NpgsqlConnection conn, NpgsqlTransaction tx, FactoryTask task) =>
        conn.QueryFirstOrDefaultAsync<Guid?>(
            OpenInSameRepoSql + " ORDER BY task_number DESC LIMIT 1", new { task.ProjectId, task.Repo }, tx);

    private const string InsertDependencySql = """
        INSERT INTO task_dependencies (task_id, depends_on, dependency_type)
        VALUES (@taskId, @depId, 'task_complete')
        ON CONFLICT DO NOTHING
        """;

    // In one transaction so a lost claim also rolls back the project's task-number increment.
    public async Task<bool> TryCreateAsync(FactoryTask task, CancellationToken ct = default)
    {
        StampNew(task);
        await using var conn = Connect();
        await conn.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        task.TaskNumber = await ClaimTaskNumberAsync(conn, tx, task.ProjectId);
        var inserted = await conn.ExecuteAsync(InsertTaskSql + " ON CONFLICT (id) DO NOTHING", InsertTaskParams(task), tx);
        if (inserted == 0)
        {
            await tx.RollbackAsync(ct);
            return false;
        }
        await tx.CommitAsync(ct);
        return true;
    }

    private static void StampNew(FactoryTask task)
    {
        task.CreatedAt = DateTime.UtcNow;
        task.UpdatedAt = DateTime.UtcNow;
        // Preserve caller-supplied status (e.g. Hold); default to Queued for backward compat.
        if (task.Status == default)
            task.Status = FactoryTaskStatus.Queued;
    }

    // Atomically claim the next task number for this project.
    private static async Task<int?> ClaimTaskNumberAsync(NpgsqlConnection conn, NpgsqlTransaction? tx, Guid? projectId)
    {
        if (!projectId.HasValue)
            return null;
        return await conn.QuerySingleAsync<int>("""
            INSERT INTO project_key_counters (project_id, next_number)
            VALUES (@projectId, 2)
            ON CONFLICT (project_id) DO UPDATE
                SET next_number = project_key_counters.next_number + 1
            RETURNING next_number - 1
            """, new { projectId = projectId.Value }, tx);
    }

    private const string InsertTaskSql = """
        INSERT INTO tasks (id, title, description, repo, repo_url, loop_ref, loop_params_json, priority, status, created_at, updated_at, project_id, goal_id, created_by, github_issue_number, source_branch, task_number, jira_issue_key, claim_id, trigger_firing_id)
        VALUES (@Id, @Title, @Description, @Repo, @RepoUrl, @LoopRef, @LoopParamsJson::jsonb, @Priority, @Status, @CreatedAt, @UpdatedAt, @ProjectId, @GoalId, @CreatedBy, @GithubIssueNumber, @SourceBranch, @TaskNumber, @JiraIssueKey, @ClaimId, @TriggerFiringId)
        """;

    private static object InsertTaskParams(FactoryTask task) => new
    {
        task.Id, task.Title, task.Description, task.Repo, task.RepoUrl,
        task.LoopRef, task.LoopParamsJson, Priority = (int)task.Priority, Status = task.Status.ToString(),
        task.CreatedAt, task.UpdatedAt, task.ProjectId, task.GoalId, task.CreatedBy,
        task.GithubIssueNumber, task.SourceBranch, task.TaskNumber, task.JiraIssueKey,
        // A task born Running (a submission's own) is born under its claim.
        task.ClaimId,
        task.TriggerFiringId
    };

    public async Task AssignProjectAsync(Guid taskId, Guid? projectId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        // Also resolve repoUrl from the project's registered repos when assigning
        string? repoUrl = null;
        if (projectId.HasValue)
        {
            repoUrl = await conn.QuerySingleOrDefaultAsync<string?>(
                """
                SELECT pr.repo_url
                FROM project_repos pr
                JOIN tasks t ON t.repo = pr.repo
                WHERE pr.project_id = @projectId AND t.id = @taskId
                """,
                new { projectId, taskId });
        }

        if (repoUrl is not null)
            await conn.ExecuteAsync(
                "UPDATE tasks SET project_id = @projectId, repo_url = @repoUrl, updated_at = now() WHERE id = @taskId",
                new { taskId, projectId, repoUrl });
        else
            await conn.ExecuteAsync(
                "UPDATE tasks SET project_id = @projectId, updated_at = now() WHERE id = @taskId",
                new { taskId, projectId });
    }

    public async Task AddDependenciesAsync(Guid taskId, IReadOnlyList<Guid> dependsOn, CancellationToken ct = default)
    {
        if (dependsOn.Count == 0) return;

        await using var conn = Connect();
        await conn.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);

        try
        {
            foreach (var depId in dependsOn)
            {
                await conn.ExecuteAsync(InsertDependencySql, new { taskId, depId }, tx);
            }

            await tx.CommitAsync(ct);
        }
        catch
        {
            await tx.RollbackAsync(ct);
            throw;
        }
    }

    public async Task<int> RemoveDependencyAsync(Guid taskId, Guid dependsOnId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        return await conn.ExecuteAsync(
            "DELETE FROM task_dependencies WHERE task_id = @taskId AND depends_on = @dependsOnId",
            new { taskId, dependsOnId });
    }

    public async Task<IReadOnlyList<FactoryTask>> GetDependenciesAsync(Guid taskId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var results = await conn.QueryAsync<FactoryTask>($"""
            SELECT {TaskColumns}
            FROM task_dependencies d
            JOIN tasks t ON t.id = d.depends_on
            WHERE d.task_id = @taskId
            ORDER BY t.created_at ASC
            """, new { taskId });
        return results.ToList();
    }

    public async Task<Dictionary<Guid, int>> GetUnmetDependencyCountsAsync(IEnumerable<Guid> taskIds, CancellationToken ct = default)
    {
        var ids = taskIds.ToArray();
        if (ids.Length == 0) return new Dictionary<Guid, int>();

        await using var conn = Connect();
        var rows = await conn.QueryAsync<(Guid TaskId, int Unmet)>("""
            SELECT d.task_id AS TaskId, COUNT(*) AS Unmet
            FROM task_dependencies d
            JOIN tasks dep ON dep.id = d.depends_on
            WHERE d.task_id = ANY(@ids) AND dep.status != 'Completed'
            GROUP BY d.task_id
            """, new { ids });

        return rows.ToDictionary(r => r.TaskId, r => r.Unmet);
    }

    public async Task UpdateDescriptionAsync(Guid id, string? title, string? description, CancellationToken ct = default)
    {
        await using var conn = Connect();
        await conn.ExecuteAsync("""
            UPDATE tasks
            SET title       = COALESCE(@title, title),
                description = COALESCE(@description, description),
                updated_at  = now()
            WHERE id = @id
            """, new { id, title, description });
    }

    public async Task<IReadOnlyList<FactoryTask>> GetHeldByProjectAsync(Guid projectId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var rows = await conn.QueryAsync<FactoryTask>(
            $"SELECT {TaskColumns} FROM tasks t WHERE t.project_id = @projectId AND t.status = 'Hold'",
            new { projectId });
        return rows.ToList();
    }

    public async Task UpdateJiraKeyAsync(Guid id, string jiraIssueKey, CancellationToken ct = default)
    {
        await using var conn = Connect();
        await conn.ExecuteAsync(new CommandDefinition(
            "UPDATE tasks SET jira_issue_key = @jiraIssueKey, updated_at = now() WHERE id = @id",
            new { id, jiraIssueKey },
            cancellationToken: ct));
    }

    public async Task<Maybe<FactoryTask>> GetByJiraKeyAsync(string jiraIssueKey, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var row = await conn.QuerySingleOrDefaultAsync<FactoryTask>(new CommandDefinition(
            // source_branch IS NULL excludes revision tasks — they share the key but are ephemeral re-runs
            $"SELECT {TaskColumns} FROM tasks t WHERE t.jira_issue_key = @jiraIssueKey AND t.source_branch IS NULL",
            new { jiraIssueKey },
            cancellationToken: ct));
        return row is null ? Maybe<FactoryTask>.None : Maybe<FactoryTask>.From(row);
    }
}
