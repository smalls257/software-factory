using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Projects;

public enum JiraIntakeError
{
    ProjectNotFound,
    JiraProjectKeyMissing,
}

public sealed record JiraIssueSummaryDto(
    string Key,
    string Summary,
    string IssueType,
    string? ParentKey,
    string Status,
    IReadOnlyList<string> Labels);

public sealed record ProjectJiraIssuesResult(
    string Jql,
    IReadOnlyList<JiraIssueSummaryDto> Issues);

public sealed record ListProjectJiraIssuesQuery(
    Guid ProjectId,
    bool ApplyFilter = false) : IQuery<Result<ProjectJiraIssuesResult, JiraIntakeError>>;

public sealed class ListProjectJiraIssuesHandler(
    IProjectRepository projects,
    IJiraClient jira,
    ILogger<ListProjectJiraIssuesHandler> logger)
    : IQueryHandler<ListProjectJiraIssuesQuery, Result<ProjectJiraIssuesResult, JiraIntakeError>>
{
    public async ValueTask<Result<ProjectJiraIssuesResult, JiraIntakeError>> Handle(
        ListProjectJiraIssuesQuery query, CancellationToken ct)
    {
        var projectMaybe = await projects.GetByIdAsync(query.ProjectId, ct);
        if (projectMaybe.HasNoValue)
            return Result.Failure<ProjectJiraIssuesResult, JiraIntakeError>(JiraIntakeError.ProjectNotFound);

        var project = projectMaybe.Value;
        if (string.IsNullOrWhiteSpace(project.JiraProjectKey))
            return Result.Failure<ProjectJiraIssuesResult, JiraIntakeError>(JiraIntakeError.JiraProjectKeyMissing);

        var activeFilter = query.ApplyFilter && HasActiveCriteria(project.IntakeFilter)
            ? project.IntakeFilter
            : null;
        var jql = JiraIntakeJqlBuilder.Build(project.JiraProjectKey, activeFilter).Value;

        var issues = activeFilter is not null
            ? await jira.SearchIssuesAsync(jql, ct)
            : await jira.SearchProjectIssuesAsync(project.JiraProjectKey.Trim(), ct);

        logger.LogInformation(
            "Listed {IssueCount} Jira issues for project {ProjectId} (applyFilter={ApplyFilter})",
            issues.Count, query.ProjectId, query.ApplyFilter);

        var summaries = issues
            .Select(i => new JiraIssueSummaryDto(i.Key, i.Summary, i.IssueType, i.EpicKey, i.Status, i.Labels ?? []))
            .ToList();
        return new ProjectJiraIssuesResult(jql, summaries);
    }

    public static bool HasActiveCriteria(JiraIntakeFilter? filter) =>
        filter is not null && (
            filter.IssueTypes is { Count: > 0 } ||
            filter.Statuses is { Count: > 0 } ||
            filter.IncludeLabels is { Count: > 0 } ||
            filter.ExcludeLabels is { Count: > 0 } ||
            !string.IsNullOrWhiteSpace(filter.ParentEpic));
}

public static class JiraRunRequestBuilder
{
    public static SubmitRunRequest Build(
        Project project,
        JiraIssue issue,
        string? loopOverride = null,
        string? repoOverride = null,
        IReadOnlyDictionary<string, object?>? parameters = null,
        string? sandboxMode = null,
        string? engine = null)
    {
        var repo = !string.IsNullOrWhiteSpace(repoOverride)
            ? repoOverride.Trim()
            : project.Repos.FirstOrDefault()?.Repo;
        var loop = string.IsNullOrWhiteSpace(loopOverride)
            ? project.DefaultLoopRef
            : loopOverride.Trim();

        return new SubmitRunRequest(
            Project: project.Name,
            TaskId: null,
            Task: FormatTaskPrompt(issue),
            Repo: repo,
            Loop: loop,
            Params: parameters,
            SandboxMode: sandboxMode,
            JiraIssueKey: issue.Key,
            Engine: engine);
    }

    public static string FormatTaskPrompt(JiraIssue issue)
    {
        var header = string.IsNullOrWhiteSpace(issue.EpicKey)
            ? $"{issue.Key} ({issue.IssueType}): {issue.Summary}"
            : $"{issue.Key} ({issue.IssueType} of {issue.EpicKey}): {issue.Summary}";

        return string.IsNullOrWhiteSpace(issue.Description)
            ? header
            : $"{header}\n\n{issue.Description}";
    }
}
