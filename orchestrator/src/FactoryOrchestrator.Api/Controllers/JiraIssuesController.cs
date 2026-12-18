using System.Net;
using System.Text.Json.Serialization;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Projects;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api/projects/{projectId:guid}/jira-issues")]
public sealed class JiraIssuesController(
    IMediator mediator,
    IJiraClient jira,
    IOptions<JiraOptions> jiraOptions,
    ILogger<JiraIssuesController> logger) : ControllerBase
{
    [HttpGet]
    public async Task<IActionResult> List(
        Guid projectId,
        [FromQuery] bool applyFilter = false,
        CancellationToken ct = default)
    {
        if (string.IsNullOrWhiteSpace(jiraOptions.Value.BaseUrl))
            return StatusCode(StatusCodes.Status503ServiceUnavailable, "jira_not_configured");

        Result<ProjectJiraIssuesResult, JiraIntakeError> result;
        try
        {
            result = await mediator.Send(new ListProjectJiraIssuesQuery(projectId, applyFilter), ct);
        }
        catch (HttpRequestException ex)
        {
            logger.LogWarning(ex, "Upstream Jira search failed for project {ProjectId}", projectId);
            return StatusCode(StatusCodes.Status502BadGateway, new { detail = "jira_upstream_unavailable" });
        }

        if (result.IsFailure)
        {
            return result.Error == JiraIntakeError.ProjectNotFound
                ? NotFound()
                : BadRequest("project has no jira_project_key configured");
        }

        var summaries = result.Value.Issues
            .Select(i => new JiraIssueSummary(i.Key, i.Summary, i.IssueType, i.ParentKey, i.Status, i.Labels,
                BuildBrowseUrl(jiraOptions.Value.BaseUrl, i.Key)))
            .ToList();

        return applyFilter
            ? Ok(new FilteredJiraIssuesResponse(result.Value.Jql, summaries))
            : Ok(summaries);
    }

    // Null when no base URL is configured: a fabricated link would send people to the wrong site.
    public static string? BuildBrowseUrl(string baseUrl, string issueKey) =>
        string.IsNullOrWhiteSpace(baseUrl) || string.IsNullOrWhiteSpace(issueKey)
            ? null
            : $"{baseUrl.Trim().TrimEnd('/')}/browse/{Uri.EscapeDataString(issueKey)}";

    [HttpPost("{key}/run")]
    public async Task<IActionResult> RunIssue(
        Guid projectId,
        string key,
        [FromBody] RunJiraIssueRequest? req,
        [FromServices] SubmitRunHandler submitRun,
        CancellationToken ct = default)
    {
        if (string.IsNullOrWhiteSpace(jiraOptions.Value.BaseUrl))
            return StatusCode(StatusCodes.Status503ServiceUnavailable, "jira_not_configured");
        if (string.IsNullOrWhiteSpace(key))
            return BadRequest(new { detail = "issue key is required" });

        var project = await mediator.Send(new GetProjectQuery(projectId), ct);
        if (project is null) return NotFound();

        var (issue, errorResult) = await TryFetchIssueAsync(projectId, key.Trim(), ct);
        if (errorResult is not null) return errorResult;

        return await SubmitJiraRunAsync(project, issue!, req, submitRun);
    }

    private async Task<(JiraIssue? Issue, IActionResult? Error)> TryFetchIssueAsync(
        Guid projectId, string key, CancellationToken ct)
    {
        try
        {
            return (await jira.GetIssueAsync(key, ct), null);
        }
        catch (HttpRequestException ex) when (ex.StatusCode == HttpStatusCode.NotFound)
        {
            return (null, NotFound(new { detail = $"Jira issue {key} not found" }));
        }
        catch (HttpRequestException ex)
        {
            logger.LogWarning(ex, "Failed to fetch Jira issue {IssueKey} for project {ProjectId}", key, projectId);
            return (null, StatusCode(StatusCodes.Status502BadGateway, new { detail = ex.Message }));
        }
    }

    private async Task<IActionResult> SubmitJiraRunAsync(
        Project project, JiraIssue issue, RunJiraIssueRequest? req, SubmitRunHandler submitRun)
    {
        var submitReq = JiraRunRequestBuilder.Build(
            project, issue, req?.Loop, req?.Repo, req?.Params, req?.SandboxMode, req?.Engine);
        var result = await submitRun.HandleAsync(submitReq, CancellationToken.None);
        if (result.IsFailure)
            return SubmitRunErrorHttpMapper.ToActionResult(result.Error);

        if (req?.PostComment == true)
            await TryPostRunCommentAsync(issue.Key, result.Value.RunId, result.Value.DashboardUrl);

        var response = new RunJiraIssueResponse(
            result.Value.RunId, result.Value.TaskId, result.Value.DashboardUrl, issue.Key);
        return Accepted(result.Value.DashboardUrl, response);
    }

    private async Task TryPostRunCommentAsync(string issueKey, Guid runId, string dashboardUrl)
    {
        try
        {
            await jira.AddCommentAsync(
                issueKey,
                $"Started Software Factory run {runId}. Dashboard: {dashboardUrl}",
                CancellationToken.None);
        }
        catch (Exception ex) when (ex is HttpRequestException or InvalidOperationException)
        {
            logger.LogWarning(ex, "Failed to post start comment on Jira issue {IssueKey}", issueKey);
        }
    }
}

public sealed record JiraIssueSummary(
    string Key,
    string Summary,
    string IssueType = "Story",
    string? ParentKey = null,
    string Status = "",
    IReadOnlyList<string>? Labels = null,
    string? Url = null);

public sealed record FilteredJiraIssuesResponse(
    string Jql,
    IReadOnlyList<JiraIssueSummary> Issues);

public sealed record RunJiraIssueRequest(
    [property: JsonPropertyName("loop")] string? Loop = null,
    [property: JsonPropertyName("repo")] string? Repo = null,
    [property: JsonPropertyName("params")] IReadOnlyDictionary<string, object?>? Params = null,
    [property: JsonPropertyName("sandbox_mode")] string? SandboxMode = null,
    [property: JsonPropertyName("post_comment")] bool PostComment = false,
    [property: JsonPropertyName("engine")] string? Engine = null);

public sealed record RunJiraIssueResponse(
    [property: JsonPropertyName("run_id")] Guid RunId,
    [property: JsonPropertyName("task_id")] Guid TaskId,
    [property: JsonPropertyName("dashboard_url")] string DashboardUrl,
    [property: JsonPropertyName("jira_issue_key")] string JiraIssueKey);
