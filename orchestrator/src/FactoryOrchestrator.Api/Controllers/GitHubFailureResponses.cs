using System.Net;
using FactoryOrchestrator.Api.Services;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>Turns a failed GitHub call into the HTTP answer that tells the owner what to fix.</summary>
public static class GitHubFailureResponses
{
    // A refusal for a missing App permission is the owner's to fix on GitHub, and a rate limit is a
    // wait; reporting either as 502 would read as our server failing.
    public static ObjectResult From(HttpRequestException ex, ILogger logger)
    {
        if (ex is GitHubApiException { Refusal: GitHubRefusal.RateLimited } limited) return RateLimited(limited, logger);
        if (ex is GitHubApiException { Refusal: GitHubRefusal.PermissionMissing } refused) return PermissionMissing(refused, logger);
        if (ex.StatusCode == HttpStatusCode.NotFound) return new NotFoundObjectResult(new { error = ex.Message });
        return new ObjectResult(new { error = ex.Message }) { StatusCode = 502 };
    }

    private static ObjectResult PermissionMissing(GitHubApiException ex, ILogger logger)
    {
        // The message carries the repo path of the refused call, so one log line names repo and permission.
        logger.LogWarning("GitHub refused a call ({Detail}); missing permission {Permission}", ex.Message, ex.RequiredPermission ?? "(not named)");
        var body = new { error = ex.Message, reason = "github_permission_missing", permission = ex.RequiredPermission };
        return new ObjectResult(body) { StatusCode = 403 };
    }

    private static ObjectResult RateLimited(GitHubApiException ex, ILogger logger)
    {
        logger.LogWarning("GitHub rate limited a call ({Detail}); retry after {RetryAfterSeconds}s", ex.Message, ex.RetryAfterSeconds);
        var body = new { error = ex.Message, reason = "github_rate_limited", retry_after_seconds = ex.RetryAfterSeconds };
        return new ObjectResult(body) { StatusCode = 429 };
    }
}
