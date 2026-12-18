using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Webhooks;

public record HandleJiraWebhookCommand(
    string IssueKey,
    string Summary,
    string Description,
    string Status,
    string IssueType,
    string EventType,
    string Repo,
    string JiraProjectKey = "") : ICommand<JiraWebhookResult>;

public record JiraWebhookResult(bool TaskCreated, bool StatusUpdated);

public sealed class HandleJiraWebhookHandler(
    ITaskSource tasks,
    ITaskRepository taskRepo,
    IProjectRepository projects,
    ILogger<HandleJiraWebhookHandler> logger) : ICommandHandler<HandleJiraWebhookCommand, JiraWebhookResult>
{
    public async ValueTask<JiraWebhookResult> Handle(HandleJiraWebhookCommand cmd, CancellationToken ct)
    {
        var existing = await taskRepo.GetByJiraKeyAsync(cmd.IssueKey, ct);

        if (cmd.EventType == "issue_created" && existing.HasNoValue)
            return await CreateTaskFromJiraAsync(cmd, ct);

        if (cmd.EventType == "issue_updated" && existing.HasValue)
            return new JiraWebhookResult(false, true);

        if (existing.HasValue)
            logger.LogDebug("Task already exists for {Key} — skipping", cmd.IssueKey);

        return new JiraWebhookResult(false, false);
    }

    private async Task<JiraWebhookResult> CreateTaskFromJiraAsync(
        HandleJiraWebhookCommand cmd, CancellationToken ct)
    {
        var matchingProjects = await ResolveProjectsAsync(cmd, ct);
        if (matchingProjects.Count == 0)
        {
            logger.LogDebug("No project for Jira issue {Key} — ignoring", cmd.IssueKey);
            return new JiraWebhookResult(false, false);
        }

        var project = matchingProjects[0];
        // Use the project's primary repo rather than the (potentially empty) cmd.Repo
        var repo = project.Repos.FirstOrDefault()?.Repo ?? string.Empty;
        // Jira-triggered tasks live outside walker phase context — PhaseName intentionally null.
        var task = new FactoryTask
        {
            Title = cmd.Summary,
            Description = cmd.Description,
            Repo = repo,
            ProjectId = project.Id,
            JiraIssueKey = cmd.IssueKey,
            CreatedBy = "jira",
            Status = FactoryTaskStatus.Hold,
        };
        await tasks.CreateAsync(task, ct);
        return new JiraWebhookResult(true, false);
    }

    // A Jira key with no repo cannot be tied to a project here: Jira-driven runs reach a project
    // through its Triggers, not through this task-creation path.
    private async Task<IReadOnlyList<Project>> ResolveProjectsAsync(
        HandleJiraWebhookCommand cmd, CancellationToken ct) =>
        string.IsNullOrEmpty(cmd.Repo)
            ? Array.Empty<Project>()
            : await projects.FindActiveByRepoAsync(cmd.Repo, ct);
}
