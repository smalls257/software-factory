using System.Net;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.GitHub;

namespace FactoryOrchestrator.Api.Services;

/// <summary>Reads repo structure and files, and scaffolds the revision workflow into a repo.</summary>
public interface IGitHubRepoContents
{
    Task<RepoTreeResponse> GetTreeAsync(string repo, CancellationToken ct = default);
    Task<RepoFileContent> GetFileAsync(string repo, string path, CancellationToken ct = default);
    Task ScaffoldRevisionWorkflowAsync(string repo, CancellationToken ct = default);
}

public sealed class GitHubRepoContentsService(IGitHubApiClient api, ILogger logger) : IGitHubRepoContents
{
    /// <summary>
    /// Returns directory nodes and existing AGENTS.md paths for a repo.
    /// </summary>
    public async Task<RepoTreeResponse> GetTreeAsync(string repo, CancellationToken ct = default)
    {
        var token = await api.GetTokenAsync(ct);

        // Resolve default branch
        var repoMeta = await api.SendAsync<JsonElement>(HttpMethod.Get, $"/repos/{repo}", token, ct: ct);
        var branch = repoMeta.GetProperty("default_branch").GetString()!;

        // Recursive tree
        var treeApi = await api.SendAsync<GitHubTreeApiResponse>(
            HttpMethod.Get, $"/repos/{repo}/git/trees/{branch}?recursive=1", token, ct: ct);

        var agentsMdPaths = treeApi.Tree
            .Where(n => n.Type == "blob" && (n.Path == "AGENTS.md" || n.Path.EndsWith("/AGENTS.md")))
            .Select(n => n.Path)
            .ToHashSet(StringComparer.Ordinal);

        // Root + all sub-directories, annotated
        var dirs = new List<RepoTreeDir>
        {
            new("", agentsMdPaths.Contains("AGENTS.md")),
        };
        dirs.AddRange(treeApi.Tree
            .Where(n => n.Type == "tree")
            .OrderBy(n => n.Path)
            .Select(n => new RepoTreeDir(n.Path, agentsMdPaths.Contains($"{n.Path}/AGENTS.md"))));

        return new RepoTreeResponse(dirs, [.. agentsMdPaths]);
    }

    /// <summary>
    /// Fetches the content + blob SHA of a file (used for the AGENTS.md editor).
    /// </summary>
    public async Task<RepoFileContent> GetFileAsync(string repo, string path, CancellationToken ct = default)
    {
        var token = await api.GetTokenAsync(ct);
        var encoded = Uri.EscapeDataString(path).Replace("%2F", "/");
        var file = await api.SendAsync<GitHubFileApiResponse>(HttpMethod.Get, $"/repos/{repo}/contents/{encoded}", token, ct: ct);

        var content = Encoding.UTF8.GetString(Convert.FromBase64String(
            file.Content.Replace("\n", "").Replace("\r", "")));

        return new RepoFileContent(path, content, file.Sha);
    }

    /// <summary>
    /// Commits the Factory revision workflow to .github/workflows/factory-revision.yml
    /// if it doesn't already exist. Silently skips on any error (missing config, no write
    /// access, etc.) so it never blocks the AddRepo flow.
    /// </summary>
    public async Task ScaffoldRevisionWorkflowAsync(string repo, CancellationToken ct = default)
    {
        const string path = RevisionWorkflowTemplate.Path;
        try
        {
            var token = await api.GetTokenAsync(ct);
            var encoded = Uri.EscapeDataString(path).Replace("%2F", "/");
            try
            {
                await api.SendAsync<JsonElement>(HttpMethod.Get, $"/repos/{repo}/contents/{encoded}", token, ct: ct);
                logger.LogDebug("ScaffoldRevisionWorkflow: {Path} already exists in {Repo} — skipping", path, repo);
                return;
            }
            catch (HttpRequestException ex) when (ex.StatusCode == HttpStatusCode.NotFound)
            {
                // File doesn't exist — create it
            }

            var base64 = Convert.ToBase64String(Encoding.UTF8.GetBytes(RevisionWorkflowTemplate.Yaml));
            await api.SendAsync<JsonElement>(HttpMethod.Put, $"/repos/{repo}/contents/{encoded}", token,
                new
                {
                    message = "chore: add Software Factory revision workflow",
                    content = base64,
                }, ct);

            logger.LogInformation(
                "ScaffoldRevisionWorkflow: committed {Path} to {Repo}. Remember to set FACTORY_ORCHESTRATOR_URL and " +
                "FACTORY_WEBHOOK_SECRET repo secrets (the latter holds GITHUB_WEBHOOK_SECRET, which verifies the signature).",
                path, repo);
        }
        catch (Exception ex)
        {
            logger.LogWarning("ScaffoldRevisionWorkflow: failed for {Repo} — {Error}", repo, ex.Message);
        }
    }
}
