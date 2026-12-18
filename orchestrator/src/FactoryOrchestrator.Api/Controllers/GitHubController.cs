using System.Net;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Runs;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>
/// GitHub repo file, issue, Actions, and Calm Studio artifact-PR operations.
/// </summary>
[ApiController]
[Route("api/github/{owner}/{repoName}")]
public class GitHubController(GitHubService github, ILogger<GitHubController> logger) : ControllerBase
{
    [HttpGet("tree")]
    public Task<IActionResult> GetTree(string owner, string repoName, CancellationToken ct) =>
        ExecuteAsync(async () => Ok(await github.GetTreeAsync($"{owner}/{repoName}", ct)));

    [HttpGet("agents-md")]
    public async Task<IActionResult> GetAgentsMd(
        string owner, string repoName, [FromQuery] string? path, CancellationToken ct)
    {
        var filePath = BuildFilePath(path);
        try
        {
            return Ok(await github.GetFileAsync($"{owner}/{repoName}", filePath, ct));
        }
        catch (HttpRequestException ex) when (ex.StatusCode == HttpStatusCode.NotFound)
        {
            return Ok(new { path = filePath, content = "", sha = (string?)null });
        }
        catch (InvalidOperationException ex) { return StatusCode(503, new { error = ex.Message }); }
        catch (HttpRequestException ex) { return GitHubFailureResponses.From(ex, logger); }
    }

    [HttpPost("agents-md-pr")]
    public Task<IActionResult> CreateAgentsMdPr(
        string owner, string repoName, [FromQuery] string? path,
        [FromBody] CreateAgentsMdPrRequest req, CancellationToken ct)
    {
        var filePath = BuildFilePath(path);
        return ExecuteAsync(async () =>
        {
            var prUrl = await github.CreateAgentsMdPrAsync(
                $"{owner}/{repoName}", filePath, req.Content, req.Sha, ct);
            return Ok(new { prUrl });
        });
    }

    [HttpPost("artifact-pr")]
    public Task<IActionResult> CreateArtifactPr(
        string owner, string repoName, [FromBody] CreateArtifactPrRequest req, CancellationToken ct)
    {
        var pathResult = ArtifactPathPolicy.Validate(req.Path);
        if (pathResult.IsFailure)
            return Task.FromResult<IActionResult>(BadRequest(new { error = pathResult.Error }));
        if (req.Content is null)
            return Task.FromResult<IActionResult>(BadRequest(new { error = "content is required" }));

        return ExecuteAsync(async () =>
        {
            var created = await github.CreateArtifactPrAsync(
                $"{owner}/{repoName}", req.BranchPrefix ?? "studio", pathResult.Value,
                req.Content, req.CommitMessage, req.PrTitle, req.PrBody, req.Sha, ct);
            return Ok(new CreateArtifactPrResponse(created.PrUrl, created.Branch, created.Path));
        });
    }

    // Delegates issue creation to the factory App installation so workers never hold a PAT.
    [HttpPost("issues")]
    public Task<IActionResult> OpenIssue(
        string owner, string repoName, [FromBody] OpenIssueRequest req, CancellationToken ct) =>
        ExecuteAsync(async () => Ok(await github.OpenIssueAsync(
            $"{owner}/{repoName}", req.Title, req.Body, req.Labels ?? [], ct)));

    [HttpGet("/api/github/status")]
    public async Task<IActionResult> GetStatus(CancellationToken ct) =>
        Ok(await github.GetStatusAsync(ct));

    [HttpGet("/api/github/repos")]
    public Task<IActionResult> ListRepos(CancellationToken ct) =>
        ExecuteAsync(async () => Ok(await github.ListReposAsync(ct)));

    [HttpGet("issues")]
    public Task<IActionResult> ListIssues(
        string owner, string repoName, [FromQuery] string state = "open",
        [FromQuery] string? labels = null, CancellationToken ct = default) =>
        state is not ("open" or "closed" or "all")
            ? Task.FromResult<IActionResult>(BadRequest(new { error = "state must be open, closed, or all" }))
            : ExecuteAsync(async () => Ok(await github.ListIssuesAsync($"{owner}/{repoName}", state, labels, ct)));

    [HttpPost("issues/{number:int}/comments")]
    public Task<IActionResult> PostIssueComment(
        string owner, string repoName, int number, [FromBody] PostIssueCommentRequest req, CancellationToken ct) =>
        string.IsNullOrWhiteSpace(req.Body)
            ? Task.FromResult<IActionResult>(BadRequest(new { error = "body is required" }))
            : ExecuteAsync(async () => Ok(await github.PostIssueCommentAsync($"{owner}/{repoName}", number, req.Body, ct)));

    [HttpPatch("issues/{number:int}")]
    public Task<IActionResult> UpdateIssue(
        string owner, string repoName, int number, [FromBody] UpdateIssueRequest req, CancellationToken ct)
    {
        if (req.State is not null && req.State is not ("open" or "closed"))
            return Task.FromResult<IActionResult>(BadRequest(new { error = "state must be open or closed" }));
        if (req.State is null && req.Labels is null)
            return Task.FromResult<IActionResult>(BadRequest(new { error = "at least one of state or labels is required" }));
        return ExecuteAsync(async () => Ok(await github.UpdateIssueAsync($"{owner}/{repoName}", number, req, ct)));
    }

    [HttpPost("issues/{number:int}/run")]
    public Task<IActionResult> RunIssue(
        string owner, string repoName, int number, [FromBody] RunIssueRequest req,
        [FromServices] SubmitRunHandler submitRun, CancellationToken ct) =>
        string.IsNullOrWhiteSpace(req.Project) || string.IsNullOrWhiteSpace(req.Loop)
            ? Task.FromResult<IActionResult>(BadRequest(new { error = "project and loop are required" }))
            : ExecuteAsync(() => RunIssueCoreAsync($"{owner}/{repoName}", number, req, submitRun, ct));

    private async Task<IActionResult> RunIssueCoreAsync(
        string repo, int number, RunIssueRequest req, SubmitRunHandler submitRun, CancellationToken ct)
    {
        var issue = await github.GetIssueAsync(repo, number, ct);
        var result = await submitRun.HandleAsync(GitHubIssuesService.BuildRunRequest(repo, issue, req), CancellationToken.None);
        if (result.IsFailure)
            return SubmitRunErrorHttpMapper.ToActionResult(result.Error);

        if (req.PostComment)
            await github.TryPostRunCommentAsync(repo, number, result.Value.RunId, req.Loop, result.Value.DashboardUrl, CancellationToken.None);

        var body = new RunIssueResponse(result.Value.RunId, result.Value.TaskId, result.Value.DashboardUrl, number);
        return Accepted(result.Value.DashboardUrl, body);
    }

    [HttpGet("actions/workflows")]
    public Task<IActionResult> ListWorkflows(string owner, string repoName, CancellationToken ct = default) =>
        ExecuteAsync(async () => Ok(await github.ListWorkflowsAsync($"{owner}/{repoName}", ct)));

    [HttpGet("branches")]
    public Task<IActionResult> ListBranches(string owner, string repoName, CancellationToken ct = default) =>
        ExecuteAsync(async () => Ok(await github.ListBranchesAsync($"{owner}/{repoName}", ct)));

    [HttpGet("actions/runs")]
    public Task<IActionResult> ListWorkflowRuns(
        string owner, string repoName, [FromQuery] string? branch = null,
        [FromQuery] string? status = null, [FromQuery] int perPage = 20, CancellationToken ct = default) =>
        ExecuteAsync(async () => Ok(await github.ListWorkflowRunsAsync($"{owner}/{repoName}", branch, status, perPage, ct)));

    [HttpGet("actions/runs/{runId:long}/jobs")]
    public Task<IActionResult> ListWorkflowRunJobs(string owner, string repoName, long runId, CancellationToken ct = default) =>
        ExecuteAsync(async () => Ok(await github.ListWorkflowRunJobsAsync($"{owner}/{repoName}", runId, ct)));

    [HttpGet("deployments")]
    public Task<IActionResult> ListDeployments(
        string owner, string repoName, [FromQuery] string? environment = null,
        [FromQuery] int perPage = 10, CancellationToken ct = default) =>
        ExecuteAsync(async () => Ok(await github.ListDeploymentsAsync($"{owner}/{repoName}", environment, perPage, ct)));

    [HttpPost("actions/workflows/{workflow}/dispatch")]
    public Task<IActionResult> DispatchWorkflow(
        string owner, string repoName, string workflow, [FromBody] DispatchWorkflowRequest req, CancellationToken ct = default) =>
        string.IsNullOrWhiteSpace(req.Ref)
            ? Task.FromResult<IActionResult>(BadRequest(new { error = "ref is required" }))
            : ExecuteAsync(async () => Accepted(await github.DispatchWorkflowAsync($"{owner}/{repoName}", workflow, req, ct)));

    private async Task<IActionResult> ExecuteAsync(Func<Task<IActionResult>> action)
    {
        try { return await action(); }
        catch (InvalidOperationException ex) { return StatusCode(503, new { error = ex.Message }); }
        catch (HttpRequestException ex) { return GitHubFailureResponses.From(ex, logger); }
    }

    private static string BuildFilePath(string? dirPath)
    {
        var trimmed = dirPath?.Trim('/') ?? "";
        return string.IsNullOrEmpty(trimmed) ? "AGENTS.md" : $"{trimmed}/AGENTS.md";
    }
}
