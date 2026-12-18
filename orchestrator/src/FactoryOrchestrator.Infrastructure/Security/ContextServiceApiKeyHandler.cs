using Microsoft.Extensions.Configuration;

namespace FactoryOrchestrator.Infrastructure.Security;

/// <summary>
/// Attaches the static X-Api-Key on every orchestrator -> context-service call,
/// mirroring the inbound ApiKeyAuthenticationHandler. One handler = one place to
/// rotate the service-to-service key. Config key: ContextServiceApiKey.
/// </summary>
public sealed class ContextServiceApiKeyHandler(IConfiguration configuration) : DelegatingHandler
{
    protected override Task<HttpResponseMessage> SendAsync(
        HttpRequestMessage request, CancellationToken cancellationToken)
    {
        var key = configuration["ContextServiceApiKey"];
        if (!string.IsNullOrEmpty(key) && !request.Headers.Contains("X-Api-Key"))
            request.Headers.Add("X-Api-Key", key);
        return base.SendAsync(request, cancellationToken);
    }
}
