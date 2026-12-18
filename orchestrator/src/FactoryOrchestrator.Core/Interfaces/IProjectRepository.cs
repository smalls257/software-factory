using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface IProjectRepository
{
    Task<Maybe<Project>> GetByIdAsync(Guid id, CancellationToken ct = default);
    Task<Maybe<Project>> GetByNameAsync(string name, CancellationToken ct = default);
    Task<IReadOnlyList<Project>> ListAsync(ProjectStatus? status = null, CancellationToken ct = default);
    Task<Project> CreateAsync(Project project, CancellationToken ct = default);
    Task UpdateAsync(Project project, CancellationToken ct = default);
    Task UpdateConfigAsync(
        Guid projectId,
        string? defaultLoopRef,
        IReadOnlyDictionary<string, object?> slotOverrides,
        JiraIntakeFilter intakeFilter,
        string? jiraProjectKey,
        string? defaultEngine,
        CancellationToken ct = default);

    /// Stores the requirements and moves the project from Intake to Architecture. Does nothing once it has left Intake.

    // Repos
    Task AddRepoAsync(ProjectRepo repo, CancellationToken ct = default);
    Task RemoveRepoAsync(Guid projectId, string repo, CancellationToken ct = default);
    Task<IReadOnlyList<Project>> FindActiveByRepoAsync(string repo, CancellationToken ct = default);

    Task DeleteAsync(Guid projectId, CancellationToken ct = default);

    // Goals
    Task<ProjectGoal> AddGoalAsync(ProjectGoal goal, CancellationToken ct = default);
    Task UpdateGoalAsync(ProjectGoal goal, CancellationToken ct = default);
}
