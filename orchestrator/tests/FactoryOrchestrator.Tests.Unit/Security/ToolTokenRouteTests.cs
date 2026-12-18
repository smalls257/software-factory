using System.Net;
using FactoryOrchestrator.Api.Security;
using FactoryOrchestrator.Infrastructure;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Security;

/// <summary>
/// A helper container's token opens only the reads its MCP tools make. Anything wider lets a
/// prompt-injected helper pull other repos through the GitHub App credential or read run logs.
/// </summary>
public class ToolTokenRouteTests
{
    private const string MachineKey = "machine-key-123";

    private static CallerKind ResolveToolGet(string path)
    {
        var identity = new LocalCallerIdentity(
            new ConfigurationBuilder()
                .AddInMemoryCollection(new Dictionary<string, string?> { ["OrchestratorApiKey"] = MachineKey })
                .Build(),
            Options.Create(new IdentityOptions()));
        var http = new DefaultHttpContext();
        http.Request.Method = "GET";
        http.Request.Path = path;
        http.Connection.RemoteIpAddress = IPAddress.Parse("172.18.0.9");
        http.Request.Headers[ToolSessionToken.HeaderName] = ToolSessionToken.Issue(MachineKey, DateTimeOffset.UtcNow);
        return identity.Resolve(http);
    }

    [Theory]
    [InlineData("/api/projects/3f2c1a")]
    [InlineData("/api/tasks")]
    [InlineData("/api/tasks/3f2c1a")]
    [InlineData("/api/runs/3f2c1a")]
    [InlineData("/api/attention")]
    public void RoutesTheToolServersCall_AreTool(string path) =>
        Assert.Equal(CallerKind.Tool, ResolveToolGet(path));

    [Theory]
    [InlineData("/api/github/some-owner/other-repo/tree")]
    [InlineData("/api/github/some-owner/other-repo/issues")]
    [InlineData("/api/runs/3f2c1a/logs")]
    [InlineData("/api/runs/3f2c1a/output")]
    [InlineData("/api/runs/3f2c1a/webhooks")]
    [InlineData("/api/projects")]
    [InlineData("/api/tasks/../github/o/r/tree")]
    public void EverythingElse_IsAnonymousForTheToken(string path) =>
        Assert.Equal(CallerKind.Anonymous, ResolveToolGet(path));

    [Fact]
    public void TokenIssuedThirteenHoursAgo_IsExpired()
    {
        var stale = ToolSessionToken.Issue(MachineKey, DateTimeOffset.UtcNow.AddHours(-13));
        Assert.False(ToolSessionToken.IsValid(MachineKey, stale, DateTimeOffset.UtcNow));
    }

    [Fact]
    public void TokenIssuedFiveHoursAgo_IsExpired()
    {
        var stale = ToolSessionToken.Issue(MachineKey, DateTimeOffset.UtcNow.AddHours(-5));
        Assert.False(ToolSessionToken.IsValid(MachineKey, stale, DateTimeOffset.UtcNow));
    }
}
