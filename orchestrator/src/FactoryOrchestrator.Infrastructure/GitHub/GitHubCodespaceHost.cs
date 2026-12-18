using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Core.Execution;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure.GitHub;

/// <summary>
/// DELETE /user/codespaces/{name}: a user endpoint, so it needs the personal token; an App
/// installation token cannot act on a person's Codespace.
/// </summary>
public sealed class GitHubCodespaceHost(
    HttpClient http,
    IGitHubAppTokenProvider tokens,
    ILogger<GitHubCodespaceHost> logger) : IKeptSandboxHost
{
    public async Task<Result<SandboxRelease, string>> ReleaseAsync(Guid runId, KeptSandbox kept, CancellationToken ct = default)
    {
        var pat = tokens.ResolvePatToken();
        if (string.IsNullOrEmpty(pat))
            return Result.Failure<SandboxRelease, string>(
                "no GitHub personal access token is configured; deleting a Codespace needs the token of the account that owns it");
        if (!KeptSandboxRules.IsSafePathSegment(kept.Name))
            return Refused("the recorded sandbox name is not a Codespace name; refusing to build a GitHub request from it");
        try
        {
            var identity = await CheckIsRunsKeptSandboxAsync(runId, kept, pat, ct);
            return identity.IsFailure || identity.Value == SandboxRelease.NotVisible ? identity : await DeleteAsync(kept.Name, pat, ct);
        }
        catch (HttpRequestException ex)
        {
            return Unreachable(kept.Name, ex);
        }
        catch (TaskCanceledException ex) when (!ct.IsCancellationRequested)
        {
            return Unreachable(kept.Name, ex);
        }
    }

    private async Task<Result<SandboxRelease, string>> DeleteAsync(string name, string pat, CancellationToken ct)
    {
        using var request = CodespaceRequest(HttpMethod.Delete, name, pat);
        using var response = await http.SendAsync(request, ct);
        return Describe(name, response.StatusCode);
    }

    // The worker reports the Codespace's API name, which carries no run identity; its display name
    // does (the worker sets it to the kept marker). Deleting only on a match stops a forged name from
    // pointing release at one of the PAT owner's unrelated Codespaces. Deleted here stands for "go on".
    private async Task<Result<SandboxRelease, string>> CheckIsRunsKeptSandboxAsync(
        Guid runId, KeptSandbox kept, string pat, CancellationToken ct)
    {
        using var request = CodespaceRequest(HttpMethod.Get, kept.Name, pat);
        using var response = await http.SendAsync(request, ct);
        if (response.StatusCode != HttpStatusCode.OK)
            return Describe(kept.Name, response.StatusCode, lookup: true);
        var shown = (await response.Content.ReadFromJsonAsync<CodespaceView>(ct))?.DisplayName;
        return shown == KeptSandboxRules.MarkerFor(runId, kept.ExpiresAt)
            ? SandboxRelease.Deleted
            : Refused($"Codespace {kept.Name} is not the kept sandbox of run {runId}; it was not deleted");
    }

    private sealed record CodespaceView([property: JsonPropertyName("display_name")] string? DisplayName);

    private Result<SandboxRelease, string> Refused(string reason)
    {
        logger.LogWarning("{Reason}", reason);
        return Result.Failure<SandboxRelease, string>(reason);
    }

    private static HttpRequestMessage CodespaceRequest(HttpMethod method, string name, string pat)
    {
        var request = new HttpRequestMessage(method, $"/user/codespaces/{Uri.EscapeDataString(name)}");
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", pat);
        request.Headers.UserAgent.ParseAdd("software-factory");
        return request;
    }

    // The worker creates Codespaces with its own token; the orchestrator deletes them with this one.
    // A 401/403 almost always means the two differ, so the message says which permission is missing.
    private static string PermissionHint(HttpStatusCode status) =>
        status is HttpStatusCode.Forbidden or HttpStatusCode.Unauthorized
            ? ". The orchestrator's GitHub token needs the codespace scope (classic) or Codespaces lifecycle admin (fine-grained), on the account that owns the Codespace"
            : "";

    private Result<SandboxRelease, string> Describe(string name, HttpStatusCode status, bool lookup = false)
    {
        if (status == HttpStatusCode.NotFound)
            return SandboxRelease.NotVisible;
        if (status == HttpStatusCode.Accepted || status == HttpStatusCode.OK)
            return SandboxRelease.Deleted;
        var action = lookup ? "look up" : "delete";
        return Refused($"GitHub refused to {action} Codespace {name}: HTTP {(int)status}{PermissionHint(status)}");
    }

    private Result<SandboxRelease, string> Unreachable(string name, Exception ex)
    {
        logger.LogError(ex, "GitHub unreachable while deleting Codespace {Codespace}", name);
        return Result.Failure<SandboxRelease, string>($"GitHub could not be reached to delete Codespace {name}: {ex.Message}");
    }
}
