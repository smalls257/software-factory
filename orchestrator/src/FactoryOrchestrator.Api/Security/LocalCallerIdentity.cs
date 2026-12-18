using System.Net;
using System.Security.Cryptography;
using System.Text;
using FactoryOrchestrator.Infrastructure;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Api.Security;

/// <summary>
/// Local single-operator deployment: the machine principal is whoever holds the internal key; the
/// operator is a browser on a trusted network (loopback by default) acting from a Studio origin.
/// Origin is checked here, not only in a proxy, so a page on another site cannot borrow the operator.
/// </summary>
public sealed class LocalCallerIdentity : ICallerIdentity
{
    private readonly IConfiguration _configuration;
    private readonly IReadOnlyList<IPNetwork> _operatorNetworks;
    private readonly HashSet<string> _allowedOrigins;

    public LocalCallerIdentity(IConfiguration configuration, IOptions<IdentityOptions> options)
    {
        _configuration = configuration;
        _operatorNetworks = Split(options.Value.OperatorNetworks).Select(IPNetwork.Parse).ToList();
        _allowedOrigins = Split(options.Value.AllowedOrigins)
            .Select(o => o.TrimEnd('/')).ToHashSet(StringComparer.OrdinalIgnoreCase);
    }

    public CallerKind Resolve(HttpContext http)
    {
        var request = http.Request;
        if (request.Headers.ContainsKey(ToolSessionToken.HeaderName)) return ResolveTool(http);
        if (request.Headers.ContainsKey(ApiKeyAuthenticationOptions.HeaderName))
            return KeyMatches(request) ? CallerKind.Machine : CallerKind.Anonymous;
        return PeerIsTrusted(http) && OriginPermits(http) ? CallerKind.Operator : CallerKind.Anonymous;
    }

    private CallerKind ResolveTool(HttpContext http)
    {
        var machineKey = _configuration["OrchestratorApiKey"] ?? "";
        var token = http.Request.Headers[ToolSessionToken.HeaderName].ToString();
        var state = ToolSessionToken.Check(machineKey, token, DateTimeOffset.UtcNow);
        if (state == ToolTokenState.Expired) http.Items[AuthFailure.ItemKey] = AuthFailure.ToolTokenExpired;
        var allowed = state == ToolTokenState.Valid && IsReadOnly(http) && ToolReadRoutes.Permits(http.Request.Path);
        return allowed ? CallerKind.Tool : CallerKind.Anonymous;
    }

    private bool KeyMatches(HttpRequest request)
    {
        var configured = _configuration["OrchestratorApiKey"];
        var presented = request.Headers[ApiKeyAuthenticationOptions.HeaderName].ToString();
        if (string.IsNullOrEmpty(configured) || string.IsNullOrEmpty(presented)) return false;
        return CryptographicOperations.FixedTimeEquals(
            Encoding.UTF8.GetBytes(presented), Encoding.UTF8.GetBytes(configured));
    }

    private bool PeerIsTrusted(HttpContext http)
    {
        var peer = http.Connection.RemoteIpAddress;
        if (peer is null) return false;
        var normalized = peer.IsIPv4MappedToIPv6 ? peer.MapToIPv4() : peer;
        return _operatorNetworks.Any(network => network.Contains(normalized));
    }

    private bool OriginPermits(HttpContext http)
    {
        var origin = BrowserOrigin(http.Request);
        if (origin is not null) return _allowedOrigins.Contains(origin);
        // Browsers always attach an origin to a cross-site write or socket upgrade, so a missing one
        // on those means a non-browser client posing as Studio; plain reads are harmless without it.
        return IsReadOnly(http);
    }

    private static string? BrowserOrigin(HttpRequest request)
    {
        var origin = request.Headers.Origin.ToString();
        if (!string.IsNullOrEmpty(origin)) return origin.TrimEnd('/');
        var referer = request.Headers.Referer.ToString();
        if (!Uri.TryCreate(referer, UriKind.Absolute, out var uri)) return null;
        return $"{uri.Scheme}://{uri.Authority}";
    }

    private static bool IsReadOnly(HttpContext http) =>
        (HttpMethods.IsGet(http.Request.Method) || HttpMethods.IsHead(http.Request.Method)
            || HttpMethods.IsOptions(http.Request.Method))
        && !http.WebSockets.IsWebSocketRequest;

    private static IEnumerable<string> Split(string list) =>
        list.Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
}
