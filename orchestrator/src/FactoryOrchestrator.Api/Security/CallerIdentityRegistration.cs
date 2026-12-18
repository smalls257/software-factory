using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.DependencyInjection;

namespace FactoryOrchestrator.Api.Security;

public static class CallerIdentityRegistration
{
    /// <summary>Policy for routes only a service may call (cycle lease, worker readiness reports).</summary>
    public const string MachineOnly = "MachineOnly";

    /// <summary>
    /// Default-deny: every route needs a machine or operator principal. Machine-only routes opt in to the
    /// stricter policy so Studio, which holds no key, is refused there even from loopback.
    /// </summary>
    public static IServiceCollection AddCallerIdentity(this IServiceCollection services, IConfiguration configuration)
    {
        services.Configure<IdentityOptions>(configuration.GetSection(IdentityOptions.Section));
        services.AddSingleton<ICallerIdentity, LocalCallerIdentity>();
        services.AddAuthentication(ApiKeyAuthenticationOptions.Scheme)
            .AddScheme<ApiKeyAuthenticationOptions, ApiKeyAuthenticationHandler>(
                ApiKeyAuthenticationOptions.Scheme, _ => { });
        services.AddAuthorization(options =>
        {
            options.FallbackPolicy = SchemePolicy().Build();
            options.AddPolicy(MachineOnly, SchemePolicy().RequireRole(nameof(CallerKind.Machine)).Build());
        });
        return services;
    }

    private static AuthorizationPolicyBuilder SchemePolicy() =>
        new AuthorizationPolicyBuilder(ApiKeyAuthenticationOptions.Scheme).RequireAuthenticatedUser();
}
