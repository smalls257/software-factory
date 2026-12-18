using System.Net;

namespace FactoryOrchestrator.Api.Services;

/// <summary>Why GitHub refused a call, so the UI can tell the owner what to fix instead of showing a server error.</summary>
public enum GitHubRefusal { Other, PermissionMissing, RateLimited }

/// <summary>
/// A GitHub refusal that keeps its HTTP status, its classified cause, and the permission GitHub says the
/// call needs, so callers never parse the message to tell "App lacks a permission" from "rate limited".
/// </summary>
public sealed class GitHubApiException(
    string message, HttpStatusCode statusCode, GitHubRefusal refusal, string? requiredPermission, int? retryAfterSeconds)
    : HttpRequestException(message, null, statusCode)
{
    private const string PermissionsHeader = "X-Accepted-GitHub-Permissions";
    private const int BodyExcerptLength = 300;

    public GitHubRefusal Refusal { get; } = refusal;

    /// <summary>The permission GitHub named in X-Accepted-GitHub-Permissions (e.g. deployments=read), or null.</summary>
    public string? RequiredPermission { get; } = requiredPermission;

    /// <summary>Seconds GitHub asked us to wait; null when it did not say.</summary>
    public int? RetryAfterSeconds { get; } = retryAfterSeconds;

    public static GitHubApiException From(HttpMethod method, string url, HttpResponseMessage response, string body)
    {
        var permission = ReadRequiredPermission(response);
        var needs = permission is null ? "" : $" (needs {permission})";
        var excerpt = body[..Math.Min(BodyExcerptLength, body.Length)];
        var message = $"GitHub {method} {url} → {(int)response.StatusCode}{needs}: {excerpt}";
        var retryAfter = (int?)response.Headers.RetryAfter?.Delta?.TotalSeconds;
        return new GitHubApiException(message, response.StatusCode, Classify(response, body), permission, retryAfter);
    }

    // GitHub signals rate limits with 403 as well as 429; without this a throttled call would be
    // reported as a missing permission and send the owner to fix settings that are fine.
    private static GitHubRefusal Classify(HttpResponseMessage response, string body)
    {
        if (response.StatusCode == HttpStatusCode.TooManyRequests || IsRateLimitSignal(response, body))
            return GitHubRefusal.RateLimited;
        return response.StatusCode == HttpStatusCode.Forbidden ? GitHubRefusal.PermissionMissing : GitHubRefusal.Other;
    }

    private static bool IsRateLimitSignal(HttpResponseMessage response, string body) =>
        response.Headers.RetryAfter is not null
        || HasHeaderValue(response, "X-RateLimit-Remaining", "0")
        || body.Contains("rate limit", StringComparison.OrdinalIgnoreCase);

    private static bool HasHeaderValue(HttpResponseMessage response, string name, string expected) =>
        response.Headers.TryGetValues(name, out var values) && values.Contains(expected);

    private static string? ReadRequiredPermission(HttpResponseMessage response) =>
        response.Headers.TryGetValues(PermissionsHeader, out var values)
            ? values.FirstOrDefault(v => !string.IsNullOrWhiteSpace(v))
            : null;
}
