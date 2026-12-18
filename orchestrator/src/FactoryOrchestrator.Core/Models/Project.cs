namespace FactoryOrchestrator.Core.Models;

public class Project
{
    public Guid Id { get; set; }
    public string Name { get; set; } = string.Empty;
    public string Description { get; set; } = string.Empty;
    public ProjectStatus Status { get; set; } = ProjectStatus.Active;
    public string Settings { get; set; } = "{}";
    public string? JiraProjectKey { get; set; }
    public string? DefaultLoopRef { get; set; }
    // Second level of the engine precedence (run, project, platform default); null defers to the platform.
    public string? DefaultEngine { get; set; }
    public Dictionary<string, object?> SlotOverrides { get; set; } = new();
    public JiraIntakeFilter IntakeFilter { get; set; } = new();
    public DateTime CreatedAt { get; set; }
    public DateTime UpdatedAt { get; set; }

    // Navigation (populated by repository)
    public List<ProjectRepo> Repos { get; set; } = [];
    public List<ProjectGoal> Goals { get; set; } = [];
}

public class ProjectRepo
{
    public Guid ProjectId { get; set; }
    public string Repo { get; set; } = string.Empty;
    public string? RepoUrl { get; set; }
    public string? TechStack { get; set; }
    public string? Conventions { get; set; }
}

public class ProjectGoal
{
    public Guid Id { get; set; }
    public Guid ProjectId { get; set; }
    public string Description { get; set; } = string.Empty;
    public GoalStatus Status { get; set; } = GoalStatus.Active;
    public DateTime CreatedAt { get; set; }
    public DateTime? CompletedAt { get; set; }
}
