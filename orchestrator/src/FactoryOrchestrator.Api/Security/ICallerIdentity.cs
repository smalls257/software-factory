using Microsoft.AspNetCore.Http;

namespace FactoryOrchestrator.Api.Security;

public enum CallerKind
{
    Anonymous,
    /// <summary>A service holding an internal API key: the worker, the orchestrator itself.</summary>
    Machine,
    /// <summary>A person using Studio.</summary>
    Operator,
    /// <summary>A helper container holding a read-only session token; never allowed to write.</summary>
    Tool,
}

/// <summary>
/// The one place that answers "who is calling". Controllers and policies never read keys, peers or
/// headers themselves, so a hosted deployment replaces this single implementation with
/// load-balancer identity (OIDC / SSO claims) and no caller changes.
/// </summary>
public interface ICallerIdentity
{
    CallerKind Resolve(HttpContext http);
}

/// <summary>
/// Why a credential that was presented was still refused. Left in HttpContext.Items by the identity so the
/// 401 can say "expired" instead of leaving a long-lived helper session guessing (Black Box).
/// </summary>
public static class AuthFailure
{
    public const string ItemKey = "auth_failure_reason";
    public const string HeaderName = "X-Auth-Failure";
    public const string ToolTokenExpired = "tool token expired";
}
