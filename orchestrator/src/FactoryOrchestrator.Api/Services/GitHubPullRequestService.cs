using System.Net;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.GitHub;

namespace FactoryOrchestrator.Api.Services;

/// <summary>Pull request reads and writes: comments, summaries, and artifact/AGENTS.md PRs.</summary>
public interface IGitHubPullRequests
{
    Task PostPrCommentAsync(string repo, int prNumber, string body, CancellationToken ct = default);
    Task<IReadOnlyList<PrReviewComment>> GetPrReviewCommentsAsync(string repo, int prNumber, CancellationToken ct = default);
    Task<PrSummary> GetPullRequestSummaryAsync(string repo, int prNumber, CancellationToken ct = default);
    Task<string> CreateAgentsMdPrAsync(string repo, string path, string content, string? existingSha, CancellationToken ct = default);
    Task<ArtifactPrResult> CreateArtifactPrAsync(string repo, string branchPrefix, string path, string content,
        string? commitMessage = null, string? prTitle = null, string? prBody = null, string? existingSha = null, CancellationToken ct = default);
}

public sealed class GitHubPullRequestService(IGitHubApiClient api, IGitHubRepoContents contents, ILogger logger) : IGitHubPullRequests
{
    public async Task PostPrCommentAsync(
        string repo,
        int prNumber,
        string body,
        CancellationToken ct = default)
    {
        var token = await api.GetTokenAsync(ct);
        try
        {
            await api.SendAsync<JsonElement>(HttpMethod.Post, $"/repos/{repo}/issues/{prNumber}/comments", token, new { body }, ct);
            logger.LogInformation("Posted comment on {Repo}#{Pr}", repo, prNumber);
        }
        catch (HttpRequestException ex)
        {
            logger.LogWarning("Failed to post PR comment on {Repo}#{Pr}: {Error}", repo, prNumber, ex.Message);
        }
    }

    /// <summary>
    /// Fetches all inline review comments on a PR (file + line level).
    /// Returns an empty list if the API call fails.
    /// </summary>
    public async Task<IReadOnlyList<PrReviewComment>> GetPrReviewCommentsAsync(
        string repo, int prNumber, CancellationToken ct = default)
    {
        var token = await api.GetTokenAsync(ct);
        try
        {
            var comments = await api.SendAsync<List<GitHubReviewCommentApiResponse>>(
                HttpMethod.Get,
                $"/repos/{repo}/pulls/{prNumber}/comments?per_page=100",
                token, ct: ct);
            return comments
                .Select(c => new PrReviewComment(c.Path, c.Line ?? c.OriginalLine ?? 0, c.Body, c.AuthorAssociation ?? ""))
                .ToList();
        }
        catch (HttpRequestException ex)
        {
            logger.LogWarning("Failed to fetch review comments for {Repo}#{Pr}: {Error}", repo, prNumber, ex.Message);
            return [];
        }
    }

    /// <summary>
    /// Fetches the current title, head branch, and diff stats for a PR directly
    /// from GitHub. No local caching — the numbers on screen must always match
    /// what's actually on GitHub right now, not a snapshot that can go stale.
    /// </summary>
    public async Task<PrSummary> GetPullRequestSummaryAsync(string repo, int prNumber, CancellationToken ct = default)
    {
        var token = await api.GetTokenAsync(ct);
        var pr = await api.SendAsync<GitHubPrApiResponse>(
            HttpMethod.Get, $"/repos/{repo}/pulls/{prNumber}", token, ct: ct);
        return new PrSummary(pr.Title, pr.Head.Ref, pr.Additions, pr.Deletions, pr.ChangedFiles);
    }
    /// <summary>
    /// Creates a branch, commits the AGENTS.md content there, then opens a pull request.
    /// Returns the PR HTML URL.
    /// </summary>
    public async Task<string> CreateAgentsMdPrAsync(
        string repo,
        string path,
        string content,
        string? existingSha,
        CancellationToken ct = default)
    {
        var result = await CreateArtifactPrAsync(
            repo,
            branchPrefix: "agents-md",
            path: path,
            content: content,
            commitMessage: $"Update {path} via Software Factory",
            prTitle: $"Update {path}",
            prBody: "Updated via the Software Factory AGENTS.md editor.",
            existingSha: existingSha,
            ct: ct);
        return result.PrUrl;
    }

    public async Task<ArtifactPrResult> CreateArtifactPrAsync(
        string repo,
        string branchPrefix,
        string path,
        string content,
        string? commitMessage = null,
        string? prTitle = null,
        string? prBody = null,
        string? existingSha = null,
        CancellationToken ct = default)
    {
        var token = await api.GetTokenAsync(ct);
        var resolvedSha = existingSha ?? await TryGetExistingFileShaAsync(repo, path, ct);

        var repoMeta = await api.SendAsync<JsonElement>(HttpMethod.Get, $"/repos/{repo}", token, ct: ct);
        var baseBranch = repoMeta.GetProperty("default_branch").GetString()!;
        var refInfo = await api.SendAsync<JsonElement>(
            HttpMethod.Get, $"/repos/{repo}/git/ref/heads/{baseBranch}", token, ct: ct);
        var baseSha = refInfo.GetProperty("object").GetProperty("sha").GetString()!;

        var branchName = BuildArtifactBranchName(branchPrefix, path);
        await api.SendAsync<JsonElement>(HttpMethod.Post, $"/repos/{repo}/git/refs", token,
            new { @ref = $"refs/heads/{branchName}", sha = baseSha }, ct);

        var encoded = Uri.EscapeDataString(path).Replace("%2F", "/");
        var base64 = Convert.ToBase64String(Encoding.UTF8.GetBytes(content));
        await api.SendAsync<JsonElement>(HttpMethod.Put, $"/repos/{repo}/contents/{encoded}", token,
            new
            {
                message = string.IsNullOrWhiteSpace(commitMessage) ? $"Update {path} via Calm Studio" : commitMessage,
                content = base64,
                sha = resolvedSha,
                branch = branchName,
            }, ct);

        var prPayload = new Dictionary<string, string>
        {
            ["title"] = string.IsNullOrWhiteSpace(prTitle) ? $"Update {path}" : prTitle,
            ["body"] = string.IsNullOrWhiteSpace(prBody) ? $"Published `{path}` via Software Factory Calm Studio." : prBody,
            ["head"] = branchName,
            ["base"] = baseBranch,
        };
        var pr = await api.SendAsync<JsonElement>(HttpMethod.Post, $"/repos/{repo}/pulls", token, prPayload, ct);

        var prUrl = pr.GetProperty("html_url").GetString()!;
        logger.LogInformation("Opened artifact PR {Url} for {Path} in {Repo}", prUrl, path, repo);
        return new ArtifactPrResult(prUrl, branchName, path);
    }

    private async Task<string?> TryGetExistingFileShaAsync(string repo, string path, CancellationToken ct)
    {
        try
        {
            return (await contents.GetFileAsync(repo, path, ct)).Sha;
        }
        catch (HttpRequestException ex) when (ex.StatusCode == HttpStatusCode.NotFound)
        {
            return null;
        }
    }

    private static string BuildArtifactBranchName(string branchPrefix, string path)
    {
        var prefix = System.Text.RegularExpressions.Regex.Replace(
            string.IsNullOrWhiteSpace(branchPrefix) ? "studio" : branchPrefix,
            @"[^a-zA-Z0-9\-_]", "-").Trim('-');
        var safePath = System.Text.RegularExpressions.Regex.Replace(path, @"[^a-zA-Z0-9\-_/]", "-").Trim('/');
        var slug = string.IsNullOrEmpty(safePath) ? "root" : safePath.Replace('/', '-');
        return $"{prefix}/{slug}-{DateTimeOffset.UtcNow.ToUnixTimeSeconds()}";
    }
}
