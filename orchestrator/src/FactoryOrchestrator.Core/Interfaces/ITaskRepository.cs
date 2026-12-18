using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

public interface ITaskRepository
{
    Task<Maybe<FactoryTask>> GetByIdAsync(Guid id, CancellationToken ct = default);
    Task<IReadOnlyList<FactoryTask>> ListAsync(
        Models.FactoryTaskStatus? status = null,
        string? repo = null,
        Guid? projectId = null,
        string? title = null,
        int? limit = null,
        int? offset = null,
        CancellationToken ct = default);
    Task<FactoryTask> CreateAsync(FactoryTask task, CancellationToken ct = default);

    /// <summary>
    /// Stores a task and its dependencies together, one caller per project at a time. Fails with the
    /// open task's id when the project already has one for the same issue in the same repo.
    /// </summary>
    Task<Result<FactoryTask, Guid>> PlanAsync(
        FactoryTask task, IReadOnlyList<Guid> dependsOn, TaskOrdering ordering, CancellationToken ct = default);

    /// <summary>
    /// Stamps the Jira issue key on a task after it has been mirrored to Jira.
    /// Called by JiraTaskSource after successful issue creation.
    /// </summary>
    Task UpdateJiraKeyAsync(Guid id, string jiraIssueKey, CancellationToken ct = default);

    /// <summary>
    /// Looks up the canonical (non-revision) task that carries the given Jira issue key.
    /// Revision tasks are excluded because they share the key but are ephemeral re-runs.
    /// </summary>
    Task<Maybe<FactoryTask>> GetByJiraKeyAsync(string jiraIssueKey, CancellationToken ct = default);
}
