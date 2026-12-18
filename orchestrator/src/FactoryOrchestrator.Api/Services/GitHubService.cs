using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// Facade over the GitHub collaborators (transport, PRs, repo contents,
/// issues, catalog, actions). Every request is authenticated as the factory App (or configured PAT).
/// Callers keep one entry point; each concern lives behind its own interface.
/// </summary>
public class GitHubService : IGitHubPrService
{
    private readonly ILogger<GitHubService> logger;
    private readonly IGitHubApiClient api;
    private readonly IGitHubPullRequests pullRequests;
    private readonly IGitHubRepoContents contents;

    public GitHubService(
        ILogger<GitHubService> logger,
        IGitHubApiClient api,
        IGitHubPullRequests pullRequests,
        IGitHubRepoContents contents)
    {
        this.logger = logger;
        this.api = api;
        this.pullRequests = pullRequests;
        this.contents = contents;
    }

    // Internal so DI sees exactly one public constructor.
    internal GitHubService(ILogger<GitHubService> logger, IGitHubAppTokenProvider tokenProvider)
        : this(logger, tokenProvider, GitHubApiClient.DefaultHttp)
    {
    }

    // Test and default composition.
    internal GitHubService(
        ILogger<GitHubService> logger, IGitHubAppTokenProvider tokenProvider, HttpClient http,
        Func<string>? getAuthMode = null)
    {
        this.logger = logger;
        api = new GitHubApiClient(tokenProvider, http, getAuthMode);
        contents = new GitHubRepoContentsService(api, logger);
        pullRequests = new GitHubPullRequestService(api, contents, logger);
    }

    public string GetAuthMode() => api.GetAuthMode();

    internal Task<T> SendApiAsync<T>(HttpMethod method, string url, object? body = null, CancellationToken ct = default) =>
        api.SendApiAsync<T>(method, url, body, ct);

    internal Task SendNoContentApiAsync(HttpMethod method, string url, object? body = null, CancellationToken ct = default) =>
        api.SendNoContentApiAsync(method, url, body, ct);

    public Task PostPrCommentAsync(string repo, int prNumber, string body, CancellationToken ct = default) =>
        pullRequests.PostPrCommentAsync(repo, prNumber, body, ct);

    public Task<IReadOnlyList<PrReviewComment>> GetPrReviewCommentsAsync(string repo, int prNumber, CancellationToken ct = default) =>
        pullRequests.GetPrReviewCommentsAsync(repo, prNumber, ct);

    public Task<PrSummary> GetPullRequestSummaryAsync(string repo, int prNumber, CancellationToken ct = default) =>
        pullRequests.GetPullRequestSummaryAsync(repo, prNumber, ct);

    public virtual Task<string> CreateAgentsMdPrAsync(string repo, string path, string content, string? existingSha, CancellationToken ct = default) =>
        pullRequests.CreateAgentsMdPrAsync(repo, path, content, existingSha, ct);

    public virtual Task<ArtifactPrResult> CreateArtifactPrAsync(
        string repo, string branchPrefix, string path, string content, string? commitMessage = null,
        string? prTitle = null, string? prBody = null, string? existingSha = null, CancellationToken ct = default) =>
        pullRequests.CreateArtifactPrAsync(repo, branchPrefix, path, content, commitMessage, prTitle, prBody, existingSha, ct);

    public virtual Task<RepoTreeResponse> GetTreeAsync(string repo, CancellationToken ct = default) => contents.GetTreeAsync(repo, ct);

    public virtual Task<RepoFileContent> GetFileAsync(string repo, string path, CancellationToken ct = default) =>
        contents.GetFileAsync(repo, path, ct);

    public virtual Task ScaffoldRevisionWorkflowAsync(string repo, CancellationToken ct = default) =>
        contents.ScaffoldRevisionWorkflowAsync(repo, ct);

    /// <summary>
    /// Opens a GitHub issue as the factory App installation, so worker processes never hold a
    /// long-lived PAT; the App identity stays inside the orchestrator.
    /// </summary>
    public virtual async Task<IssueRef> OpenIssueAsync(
        string repo, string title, string body, IReadOnlyList<string> labels, CancellationToken ct = default)
    {
        var token = await api.GetTokenAsync(ct);
        var result = await api.SendAsync<JsonElement>(HttpMethod.Post, $"/repos/{repo}/issues", token, new { title, body, labels }, ct);
        var url = result.GetProperty("html_url").GetString()!;
        logger.LogInformation("Opened issue {Url} on {Repo}", url, repo);
        return new IssueRef(result.GetProperty("number").GetInt32(), url);
    }

    public Task<GitHubStatusResponse> GetStatusAsync(CancellationToken ct = default) =>
        GitHubIssuesService.GetStatusAsync(this, ct);

    public Task<IReadOnlyList<GitHubRepoSummary>> ListReposAsync(CancellationToken ct = default) =>
        GitHubIssuesService.ListReposAsync(this, ct);

    public Task<IReadOnlyList<GitHubIssueDto>> ListIssuesAsync(
        string repo, string state = "open", string? labels = null, CancellationToken ct = default) =>
        GitHubIssuesService.ListIssuesAsync(this, repo, state, labels, ct);

    public Task<GitHubIssueDto> GetIssueAsync(string repo, int number, CancellationToken ct = default) =>
        GitHubIssuesService.GetIssueAsync(this, repo, number, ct);

    public Task<GitHubIssueCommentDto> PostIssueCommentAsync(
        string repo, int number, string body, CancellationToken ct = default) =>
        GitHubIssuesService.PostCommentAsync(this, repo, number, body, ct);

    public Task<GitHubIssueDto> UpdateIssueAsync(
        string repo, int number, UpdateIssueRequest req, CancellationToken ct = default) =>
        GitHubIssuesService.UpdateIssueAsync(this, repo, number, req, ct);

    public Task<IReadOnlyList<GitHubWorkflowDto>> ListWorkflowsAsync(string repo, CancellationToken ct = default) =>
        GitHubRepoCatalogReadService.ListWorkflowsAsync(this, repo, ct);

    public Task<IReadOnlyList<GitHubBranchDto>> ListBranchesAsync(string repo, CancellationToken ct = default) =>
        GitHubRepoCatalogReadService.ListBranchesAsync(this, repo, ct);

    public Task<IReadOnlyList<GitHubWorkflowRunDto>> ListWorkflowRunsAsync(
        string repo, string? branch = null, string? status = null, int perPage = 20, CancellationToken ct = default) =>
        GitHubActionsReadService.ListWorkflowRunsAsync(this, repo, branch, status, perPage, ct);

    public Task<IReadOnlyList<GitHubWorkflowJobDto>> ListWorkflowRunJobsAsync(
        string repo, long runId, CancellationToken ct = default) =>
        GitHubActionsReadService.ListWorkflowRunJobsAsync(this, repo, runId, ct);

    public Task<IReadOnlyList<GitHubDeploymentDto>> ListDeploymentsAsync(
        string repo, string? environment = null, int perPage = 10, CancellationToken ct = default) =>
        GitHubActionsReadService.ListDeploymentsAsync(this, repo, environment, perPage, ct);

    public Task<DispatchWorkflowResponse> DispatchWorkflowAsync(
        string repo, string workflow, DispatchWorkflowRequest req, CancellationToken ct = default) =>
        GitHubActionsReadService.DispatchWorkflowAsync(this, repo, workflow, req, ct);

    public async Task TryPostRunCommentAsync(
        string repo, int number, Guid runId, string loop, string dashboardUrl, CancellationToken ct = default)
    {
        var body = $"Started Software Factory run `{runId}` (`{loop}`).\n\nDashboard: {dashboardUrl}";
        try
        {
            await PostIssueCommentAsync(repo, number, body, ct);
        }
        catch (Exception ex) when (ex is InvalidOperationException or HttpRequestException)
        {
            logger.LogWarning("Failed to post run link comment on {Repo}#{Number}: {Error}", repo, number, ex.Message);
        }
    }
}
