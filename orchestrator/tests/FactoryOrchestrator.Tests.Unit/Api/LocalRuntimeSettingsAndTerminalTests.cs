using System.Net;
using System.Net.WebSockets;
using System.Text;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Pi;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Http.Features;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Api;

public sealed class LocalRuntimeSettingsAndTerminalTests
{
    private sealed class InMemorySettings : IFactorySettingsRepository
    {
        public Dictionary<string, string> Store { get; } = [];

        public Task<string?> GetAsync(string key, CancellationToken ct = default) =>
            Task.FromResult(Store.GetValueOrDefault(key));

        public Task SetAsync(string key, string value, CancellationToken ct = default)
        {
            Store[key] = value;
            return Task.CompletedTask;
        }

        public Task<Dictionary<string, string>> GetAllAsync(CancellationToken ct = default) =>
            Task.FromResult(new Dictionary<string, string>(Store));
    }

    [Fact]
    public async Task GetLocalRuntime_ReturnsBridgeHealthAndDefaultsToFalse()
    {
        var repo = new InMemorySettings();
        var bridge = Substitute.For<ILocalRuntimeBridge>();
        bridge.GetHealthAsync(Arg.Any<CancellationToken>())
            .Returns(new LocalRuntimeHealth(true, true, "1.0.24", "http://host.docker.internal:8099"));

        var sut = new SettingsController(repo, NullLogger<SettingsController>.Instance, bridge);

        var ok = Assert.IsType<OkObjectResult>(await sut.GetLocalRuntime());
        var payload = Assert.IsType<LocalRuntimeSettingsResponse>(ok.Value);

        Assert.True(payload.BridgeReachable);
        Assert.True(payload.CliInstalled);
        Assert.Equal("1.0.24", payload.Version);
        Assert.Equal("http://host.docker.internal:8099", payload.BridgeUrl);
        Assert.False(payload.UseLocalCliForChat);
        Assert.False(payload.UseLocalClaudeForChat);
    }

    [Fact]
    public async Task PutLocalRuntime_PersistsFlagAndHelperProvider_AndEvictsSessionPool()
    {
        var repo = new InMemorySettings();
        var bridge = Substitute.For<ILocalRuntimeBridge>();
        bridge.GetHealthAsync(Arg.Any<CancellationToken>())
            .Returns(new LocalRuntimeHealth(true, true, "1.0.24", "http://host.docker.internal:8099"));
        var pool = Substitute.For<IPiSessionPool>();

        var sut = new SettingsController(repo, NullLogger<SettingsController>.Instance, bridge, pool);

        var enableOk = Assert.IsType<OkObjectResult>(
            await sut.PutLocalRuntime(new LocalRuntimeSettingsRequest(UseLocalCliForChat: true)));
        var enabledPayload = Assert.IsType<LocalRuntimeSettingsResponse>(enableOk.Value);

        Assert.True(enabledPayload.UseLocalCliForChat);
        Assert.True(enabledPayload.UseLocalClaudeForChat);
        Assert.Equal("true", repo.Store[SettingsController.UseLocalForChatKey]);
        Assert.Equal("claude-code", repo.Store[SettingsController.HelperProviderKey]);
        await pool.Received(1).EvictWhereAsync(Arg.Any<Func<PiSession, bool>>());

        var disableOk = Assert.IsType<OkObjectResult>(
            await sut.PutLocalRuntime(new LocalRuntimeSettingsRequest(UseLocalCliForChat: false)));
        var disabledPayload = Assert.IsType<LocalRuntimeSettingsResponse>(disableOk.Value);

        Assert.False(disabledPayload.UseLocalCliForChat);
        Assert.Equal("false", repo.Store[SettingsController.UseLocalForChatKey]);
        Assert.Equal("", repo.Store[SettingsController.HelperProviderKey]);
    }

    [Fact]
    public async Task HttpLocalRuntimeBridge_GetHealthAsync_ParsesOkAndHandlesUnreachableWithoutThrowing()
    {
        var config = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["HOST_CLI_BRIDGE_URL"] = "http://bridge.local:8099",
                ["HOST_CLI_BRIDGE_TOKEN"] = "tok-123",
            })
            .Build();

        string? sentToken = null;
        var okHandler = new StubHttpHandler((req, _) =>
        {
            sentToken = req.Headers.GetValues("X-Bridge-Token").SingleOrDefault();
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(
                    """{"status":"ok","connected":true,"executable":"claude","version":"2.1.0"}""",
                    Encoding.UTF8, "application/json"),
            });
        });

        var okBridge = new HttpLocalRuntimeBridge(
            new HttpClient(okHandler), config, NullLogger<HttpLocalRuntimeBridge>.Instance);
        var health = await okBridge.GetHealthAsync();

        Assert.Equal("tok-123", sentToken);
        Assert.True(health.BridgeReachable);
        Assert.True(health.CliInstalled);
        Assert.Equal("2.1.0", health.Version);

        var downHandler = new StubHttpHandler((_, _) => throw new HttpRequestException("refused"));
        var downBridge = new HttpLocalRuntimeBridge(
            new HttpClient(downHandler), config, NullLogger<HttpLocalRuntimeBridge>.Instance);
        var downHealth = await downBridge.GetHealthAsync();

        Assert.False(downHealth.BridgeReachable);
        Assert.False(downHealth.CliInstalled);
        Assert.Null(downHealth.Version);
    }

    [Theory]
    [InlineData("local_cli", "false")]
    [InlineData("local_claude", "false")]
    [InlineData(null, "true")]
    public async Task TerminalController_RelaysToLocalRuntimeBridge_WhenRuntimeOrSettingRequestsIt(
        string? runtimeParam, string useLocalSetting)
    {
        var projectId = Guid.NewGuid();
        var projects = Substitute.For<IProjectRepository>();
        projects.GetByIdAsync(projectId, Arg.Any<CancellationToken>())
            .Returns(Maybe.From(new Project { Id = projectId, Name = "demo" }));

        var repo = new InMemorySettings();
        repo.Store[SettingsController.UseLocalForChatKey] = useLocalSetting;

        var bridge = Substitute.For<ILocalRuntimeBridge>();
        var fakeWs = Substitute.For<WebSocket>();

        var controller = new TerminalController(
            Substitute.For<IConversationRepository>(),
            projects,
            Substitute.For<IAgentConfigClient>(),
            Substitute.For<ITerminalSessionFactory>(),
            Substitute.For<IActiveAgentContainerRegistry>(),
            Options.Create(new PiConversationOptions()),
            NullLogger<TerminalController>.Instance,
            repo,
            bridge);

        var httpContext = new DefaultHttpContext();
        httpContext.Features.Set<IHttpWebSocketFeature>(new StubWebSocketFeature(fakeWs));
        controller.ControllerContext = new ControllerContext { HttpContext = httpContext };

        await controller.TerminalAsync(projectId, role: "helper", cols: 120, rows: 36, runtime: runtimeParam);

        await bridge.Received(1).RelayPtyAsync(fakeWs, 120, 36, Arg.Any<CancellationToken>());
    }

    private sealed class StubHttpHandler(
        Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> responder) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
            => responder(request, cancellationToken);
    }

    private sealed class StubWebSocketFeature(WebSocket socket) : IHttpWebSocketFeature
    {
        public bool IsWebSocketRequest => true;
        public Task<WebSocket> AcceptAsync(WebSocketAcceptContext context) => Task.FromResult(socket);
    }
}
