using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;

namespace FactoryOrchestrator.Infrastructure.Persistence;

public class ProjectRepository(NpgsqlDataSource dataSource) : IProjectRepository
{
    private NpgsqlConnection Connect() => dataSource.CreateConnection();

    public async Task<Maybe<Project>> GetByIdAsync(Guid id, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var row = await conn.QuerySingleOrDefaultAsync<ProjectRow>(
            "SELECT * FROM projects WHERE id = @id", new { id });

        if (row is null) return Maybe<Project>.None;

        var project = row.ToDomain();
        await HydrateAssociationsAsync(conn, project);
        return Maybe<Project>.From(project);
    }

    public async Task<Maybe<Project>> GetByNameAsync(string name, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var row = await conn.QuerySingleOrDefaultAsync<ProjectRow>(
            "SELECT * FROM projects WHERE name = @name", new { name });

        if (row is null) return Maybe<Project>.None;

        var project = row.ToDomain();
        await HydrateAssociationsAsync(conn, project);
        return Maybe<Project>.From(project);
    }

    private static async Task HydrateAssociationsAsync(NpgsqlConnection conn, Project project)
    {
        var id = project.Id;
        project.Repos = (await conn.QueryAsync<ProjectRepo>(
            "SELECT * FROM project_repos WHERE project_id = @id", new { id })).ToList();

        project.Goals = (await conn.QueryAsync<ProjectGoal>(
            "SELECT * FROM project_goals WHERE project_id = @id ORDER BY created_at ASC", new { id })).ToList();
    }

    public async Task<IReadOnlyList<Project>> ListAsync(ProjectStatus? status = null, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var sql = "SELECT * FROM projects WHERE 1=1";
        var parameters = new DynamicParameters();

        if (status.HasValue)
        {
            sql += " AND status = @status";
            parameters.Add("status", status.Value.ToString());
        }

        sql += " ORDER BY created_at DESC";
        var projects = (await conn.QueryAsync<ProjectRow>(sql, parameters))
            .Select(row => row.ToDomain()).ToList();

        if (projects.Count == 0) return projects;

        await HydrateBatchAssociationsAsync(conn, projects);
        return projects;
    }

    private static async Task HydrateBatchAssociationsAsync(NpgsqlConnection conn, List<Project> projects)
    {
        var projectIds = projects.Select(project => project.Id).ToArray();
        var reposByProject = (await conn.QueryAsync<ProjectRepo>(
            "SELECT * FROM project_repos WHERE project_id = ANY(@ids)", new { ids = projectIds }))
            .ToLookup(repo => repo.ProjectId);
        var goalsByProject = (await conn.QueryAsync<ProjectGoal>(
            "SELECT * FROM project_goals WHERE project_id = ANY(@ids) ORDER BY created_at ASC", new { ids = projectIds }))
            .ToLookup(goal => goal.ProjectId);

        foreach (var project in projects)
        {
            project.Repos = reposByProject[project.Id].ToList();
            project.Goals = goalsByProject[project.Id].ToList();
        }
    }

    public async Task<Project> CreateAsync(Project project, CancellationToken ct = default)
    {
        project.Id = Guid.NewGuid();
        project.CreatedAt = DateTime.UtcNow;
        project.UpdatedAt = DateTime.UtcNow;
        project.Status = ProjectStatus.Active;

        await using var conn = Connect();
        await conn.ExecuteAsync("""
            INSERT INTO projects (id, name, description, status, jira_project_key,
                default_loop_ref, slot_overrides_json, intake_filter_json, created_at, updated_at)
            VALUES (@Id, @Name, @Description, @Status, @JiraProjectKey,
                @DefaultLoopRef, @SlotOverridesJson::jsonb, @IntakeFilterJson::jsonb, @CreatedAt, @UpdatedAt)
            """, BuildCreateParams(project));

        return project;
    }

    private static object BuildCreateParams(Project project) => new
    {
        project.Id, project.Name, project.Description,
        Status = project.Status.ToString(),
        project.JiraProjectKey,
        project.DefaultLoopRef,
        SlotOverridesJson = ProjectConfigJson.SerializeSlotOverrides(project.SlotOverrides),
        IntakeFilterJson = ProjectConfigJson.SerializeIntakeFilter(project.IntakeFilter),
        project.CreatedAt, project.UpdatedAt,
    };

    public async Task UpdateAsync(Project project, CancellationToken ct = default)
    {
        project.UpdatedAt = DateTime.UtcNow;

        await using var conn = Connect();
        await conn.ExecuteAsync("""
            UPDATE projects SET name = @Name, description = @Description,
                status = @Status, updated_at = @UpdatedAt
            WHERE id = @Id
            """, new
        {
            project.Id, project.Name, project.Description,
            Status = project.Status.ToString(), project.UpdatedAt
        });
    }

    public async Task UpdateConfigAsync(
        Guid projectId, string? defaultLoopRef, IReadOnlyDictionary<string, object?> slotOverrides,
        JiraIntakeFilter intakeFilter, string? jiraProjectKey, string? defaultEngine, CancellationToken ct = default)
    {
        await using var conn = Connect();
        await conn.ExecuteAsync("""
            UPDATE projects
               SET default_loop_ref = @defaultLoopRef,
                   default_engine = @defaultEngine,
                   slot_overrides_json = @slotOverridesJson::jsonb,
                   intake_filter_json = @intakeFilterJson::jsonb,
                   jira_project_key = @jiraProjectKey,
                   updated_at = now()
             WHERE id = @projectId
            """, new
        {
            projectId, defaultLoopRef, jiraProjectKey, defaultEngine,
            slotOverridesJson = ProjectConfigJson.SerializeSlotOverrides(slotOverrides),
            intakeFilterJson = ProjectConfigJson.SerializeIntakeFilter(intakeFilter),
        });
    }

    public async Task DeleteAsync(Guid projectId, CancellationToken ct = default)
    {
        await using var conn = Connect();
        await conn.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);
        try
        {
            // Tasks reference project_id and goal_id without CASCADE — nullify first
            await conn.ExecuteAsync(
                "UPDATE tasks SET project_id = NULL, goal_id = NULL WHERE project_id = @projectId",
                new { projectId }, tx);

            await conn.ExecuteAsync(
                "DELETE FROM projects WHERE id = @projectId",
                new { projectId }, tx);

            await tx.CommitAsync(ct);
        }
        catch
        {
            await tx.RollbackAsync(ct);
            throw;
        }
    }

    public async Task AddRepoAsync(ProjectRepo repo, CancellationToken ct = default)
    {
        await using var conn = Connect();
        await conn.ExecuteAsync("""
            INSERT INTO project_repos (project_id, repo, repo_url, tech_stack, conventions)
            VALUES (@ProjectId, @Repo, @RepoUrl, @TechStack, @Conventions)
            ON CONFLICT (project_id, repo) DO UPDATE SET
                repo_url = EXCLUDED.repo_url, tech_stack = EXCLUDED.tech_stack, conventions = EXCLUDED.conventions
            """, new { repo.ProjectId, repo.Repo, repo.RepoUrl, repo.TechStack, repo.Conventions });
    }

    public async Task RemoveRepoAsync(Guid projectId, string repo, CancellationToken ct = default)
    {
        await using var conn = Connect();
        await conn.ExecuteAsync(
            "DELETE FROM project_repos WHERE project_id = @projectId AND repo = @repo",
            new { projectId, repo });
    }

    public async Task<ProjectGoal> AddGoalAsync(ProjectGoal goal, CancellationToken ct = default)
    {
        goal.Id = Guid.NewGuid();
        goal.CreatedAt = DateTime.UtcNow;
        goal.Status = GoalStatus.Active;

        await using var conn = Connect();
        await conn.ExecuteAsync("""
            INSERT INTO project_goals (id, project_id, description, status, created_at)
            VALUES (@Id, @ProjectId, @Description, @Status, @CreatedAt)
            """, new
        {
            goal.Id, goal.ProjectId, goal.Description,
            Status = goal.Status.ToString(), goal.CreatedAt
        });

        return goal;
    }

    public async Task UpdateGoalAsync(ProjectGoal goal, CancellationToken ct = default)
    {
        await using var conn = Connect();
        await conn.ExecuteAsync("""
            UPDATE project_goals SET status = @Status, completed_at = @CompletedAt
            WHERE id = @Id
            """, new
        {
            goal.Id, Status = goal.Status.ToString(), goal.CompletedAt
        });
    }

    public async Task<IReadOnlyList<Project>> FindActiveByRepoAsync(string repo, CancellationToken ct = default)
    {
        await using var conn = Connect();
        var projectIds = (await conn.QueryAsync<Guid>("""
            SELECT DISTINCT pr.project_id FROM project_repos pr
            JOIN projects p ON p.id = pr.project_id
            WHERE pr.repo = @repo AND p.status = 'Active'
            """, new { repo })).ToList();

        if (projectIds.Count == 0) return [];

        var results = new List<Project>();
        foreach (var id in projectIds)
        {
            var projectMaybe = await GetByIdAsync(id, ct);
            if (projectMaybe.HasValue) results.Add(projectMaybe.Value);
        }
        return results;
    }
}
