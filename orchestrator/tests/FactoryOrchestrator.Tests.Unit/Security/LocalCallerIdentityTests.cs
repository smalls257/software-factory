using System.Net;
using FactoryOrchestrator.Api.Security;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Security;

public class LocalCallerIdentityTests
{
    private const string MachineKey = "machine-key-123";
    private const string StudioOrigin = "http://localhost:3000";

    private static LocalCallerIdentity Identity(IdentityOptions? options = null) => new(
        new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?> { ["OrchestratorApiKey"] = MachineKey })
            .Build(),
        Options.Create(options ?? new IdentityOptions()));

    private static DefaultHttpContext Request(
        string method = "GET", string peer = "127.0.0.1", string? origin = null,
        string? key = null, string? referer = null)
    {
        var http = new DefaultHttpContext();
        http.Request.Method = method;
        http.Connection.RemoteIpAddress = IPAddress.Parse(peer);
        if (origin is not null) http.Request.Headers.Origin = origin;
        if (referer is not null) http.Request.Headers.Referer = referer;
        if (key is not null) http.Request.Headers["X-Api-Key"] = key;
        return http;
    }

    [Fact]
    public void ValidKey_IsMachine_FromAnyPeerWithoutOrigin() =>
        Assert.Equal(CallerKind.Machine, Identity().Resolve(Request("POST", "203.0.113.9", key: MachineKey)));

    [Fact]
    public void WrongKey_IsAnonymous_EvenFromLoopback() =>
        Assert.Equal(CallerKind.Anonymous, Identity().Resolve(Request(origin: StudioOrigin, key: "nope")));

    [Fact]
    public void LoopbackBrowserWithStudioOrigin_IsOperator() =>
        Assert.Equal(CallerKind.Operator, Identity().Resolve(Request("POST", origin: StudioOrigin)));

    [Fact]
    public void ForeignOrigin_IsAnonymous() =>
        Assert.Equal(CallerKind.Anonymous, Identity().Resolve(Request("POST", origin: "http://evil.example")));

    [Fact]
    public void PostWithoutOriginOrReferer_IsAnonymous() =>
        Assert.Equal(CallerKind.Anonymous, Identity().Resolve(Request("POST")));

    [Fact]
    public void PostWithStudioReferer_IsOperator() =>
        Assert.Equal(CallerKind.Operator,
            Identity().Resolve(Request("POST", referer: "http://localhost:3000/projects/1")));

    [Fact]
    public void GetWithoutOrigin_IsOperator() =>
        Assert.Equal(CallerKind.Operator, Identity().Resolve(Request()));

    [Fact]
    public void LanPeer_IsAnonymous() =>
        Assert.Equal(CallerKind.Anonymous, Identity().Resolve(Request(peer: "192.168.1.50", origin: StudioOrigin)));

    [Fact]
    public void ConfiguredNetwork_IsOperator()
    {
        var widened = new IdentityOptions { OperatorNetworks = "127.0.0.0/8,172.16.0.0/12" };
        Assert.Equal(CallerKind.Operator, Identity(widened).Resolve(Request(peer: "172.19.0.4", origin: StudioOrigin)));
    }

    [Fact]
    public void UnknownPeer_IsAnonymous()
    {
        var http = Request(origin: StudioOrigin);
        http.Connection.RemoteIpAddress = null;
        Assert.Equal(CallerKind.Anonymous, Identity().Resolve(http));
    }

    private static DefaultHttpContext WithToolToken(string method, string token)
    {
        var http = Request(method, peer: "172.18.0.9");
        http.Request.Path = "/api/tasks";
        http.Request.Headers["X-Tool-Token"] = token;
        return http;
    }

    [Fact]
    public void ToolToken_ReadsAsToolFromAnyPeer() =>
        Assert.Equal(CallerKind.Tool, Identity().Resolve(
            WithToolToken("GET", FactoryOrchestrator.Infrastructure.ToolSessionToken.Issue(MachineKey, DateTimeOffset.UtcNow))));

    [Fact]
    public void ToolToken_CannotWrite() =>
        Assert.Equal(CallerKind.Anonymous, Identity().Resolve(
            WithToolToken("POST", FactoryOrchestrator.Infrastructure.ToolSessionToken.Issue(MachineKey, DateTimeOffset.UtcNow))));

    [Fact]
    public void ForgedToolToken_IsAnonymous() =>
        Assert.Equal(CallerKind.Anonymous, Identity().Resolve(WithToolToken("GET", "1.abcdef")));

    [Fact]
    public void ExpiredToolToken_IsAnonymousButSaysItExpired()
    {
        var expired = FactoryOrchestrator.Infrastructure.ToolSessionToken.Issue(MachineKey, DateTimeOffset.UtcNow.AddDays(-2));
        var http = WithToolToken("GET", expired);

        Assert.Equal(CallerKind.Anonymous, Identity().Resolve(http));
        Assert.Equal("tool token expired", http.Items["auth_failure_reason"]);
    }

    [Fact]
    public void ForgedToolToken_GivesNoReasonSoItCannotProbeExpiry()
    {
        var http = WithToolToken("GET", "1.abcdef");

        Identity().Resolve(http);

        Assert.False(http.Items.ContainsKey("auth_failure_reason"));
    }
}
