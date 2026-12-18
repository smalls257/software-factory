namespace FactoryOrchestrator.Api.Controllers;

// Request DTOs for ProjectsController, extracted to keep the controller under the
// 200-line threshold while keeping the types in the same namespace.

public sealed record CreateProjectRequest(
    string Name,
    string? Description = null,
    string? JiraProjectKey = null,
    RepoSpec? Repo = null);

public sealed record RepoSpec(string Repo, string? RepoUrl = null, string? TechStack = null);

public record UpdateProjectRequest(string Name, string? Description = null);

public sealed record UpdateProjectConfigRequest(
    string? DefaultLoopRef = null,
    Dictionary<string, object?>? SlotOverrides = null,
    FactoryOrchestrator.Core.Models.JiraIntakeFilter? IntakeFilter = null,
    string? JiraProjectKey = null,
    string? DefaultEngine = null);
public record AddRepoRequest(string Repo, string? RepoUrl = null, string? TechStack = null, string? Conventions = null);
public record AddGoalRequest(string Description);
public record UpdateGoalRequest(string Status);
