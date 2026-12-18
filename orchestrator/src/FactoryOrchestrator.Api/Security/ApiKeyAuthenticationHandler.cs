using System.Security.Claims;
using System.Text.Encodings.Web;
using Microsoft.AspNetCore.Authentication;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Api.Security;

/// <summary>
/// Turns the <see cref="ICallerIdentity"/> answer into a ClaimsPrincipal carrying one role claim
/// (machine or operator). Keys, peers and origins are not inspected here; that is the seam's job.
/// </summary>
public sealed class ApiKeyAuthenticationHandler(
    IOptionsMonitor<ApiKeyAuthenticationOptions> options,
    ILoggerFactory logger,
    UrlEncoder encoder,
    ICallerIdentity callers)
    : AuthenticationHandler<ApiKeyAuthenticationOptions>(options, logger, encoder)
{
    protected override Task<AuthenticateResult> HandleAuthenticateAsync()
    {
        var kind = callers.Resolve(Context);
        if (kind == CallerKind.Anonymous)
            return Task.FromResult(AuthenticateResult.NoResult());

        var identity = new ClaimsIdentity(
            [new Claim(ClaimTypes.Name, kind.ToString()), new Claim(ClaimTypes.Role, kind.ToString())],
            ApiKeyAuthenticationOptions.Scheme);
        var ticket = new AuthenticationTicket(new ClaimsPrincipal(identity), ApiKeyAuthenticationOptions.Scheme);
        return Task.FromResult(AuthenticateResult.Success(ticket));
    }

    protected override async Task HandleChallengeAsync(AuthenticationProperties properties)
    {
        Response.StatusCode = StatusCodes.Status401Unauthorized;
        if (Context.Items[AuthFailure.ItemKey] is not string reason) return;
        Logger.LogWarning("{Path} refused: {Reason}; the helper session must be restarted to get a fresh token", Context.Request.Path, reason);
        Response.Headers[AuthFailure.HeaderName] = reason;
        await Response.WriteAsJsonAsync(new { error = reason });
    }
}
