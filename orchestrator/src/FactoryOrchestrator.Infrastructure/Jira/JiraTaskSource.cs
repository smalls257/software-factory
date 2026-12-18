using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Infrastructure.Jira;

public sealed class JiraTaskSource(
    ITaskSource inner,
    IJiraClient jira,
    ITaskRepository taskRepo,
    IOptions<JiraOptions> options,
    ILogger<JiraTaskSource> logger) : ITaskSource
{
    public Task<Maybe<FactoryTask>> GetByIdAsync(Guid id, CancellationToken ct = default) =>
        inner.GetByIdAsync(id, ct);

    public Task<IReadOnlyList<FactoryTask>> ListAsync(
        FactoryTaskStatus? status = null, string? repo = null,
        Guid? projectId = null, int? limit = null, int? offset = null,
        CancellationToken ct = default) =>
        inner.ListAsync(status, repo, projectId, limit, offset, ct);

    public async Task<FactoryTask> CreateAsync(FactoryTask task, CancellationToken ct = default)
    {
        var created = await inner.CreateAsync(task, ct);

        if (created.JiraIssueKey is not null)
            return created;

        try
        {
            var issueType = ResolveIssueType(created.LoopRef);
            var key = await jira.CreateIssueAsync(
                options.Value.ProjectKey, created.Title,
                created.Description, issueType, null, ct);
            created.JiraIssueKey = key;
            await taskRepo.UpdateJiraKeyAsync(created.Id, key, ct);
        }
        catch (Exception ex)
        {
            logger.LogWarning(ex, "Failed to mirror task {TaskId} to Jira — continuing", created.Id);
        }

        return created;
    }

    private string ResolveIssueType(string? loopRef)
    {
        var name = string.IsNullOrEmpty(loopRef) ? "" : loopRef.Split('@', 2)[0];
        return options.Value.IssueTypeMapping.TryGetValue(name, out var mapped)
            ? mapped : "Task";
    }
}
