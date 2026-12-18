using System.Net;
using System.Text;
using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Pi;

public sealed class HttpHostClaudeProcessLauncherTests
{
    [Fact]
    public async Task PiSession_WithHttpHostClaudeLauncher_StreamsNdjsonTokensAndSendsBridgeTokenHeader()
    {
        HttpRequestMessage? capturedRequest = null;
        string? capturedBody = null;

        var ndjson = string.Join("\n",
            """{"type":"text_delta","text":"Hello "}""",
            """{"type":"text_delta","text":"from host CLI!"}""",
            """{"type":"done","text":"Hello from host CLI!","tokens":42,"turns":1}""") + "\n";

        var handler = new StubHttpMessageHandler(async (req, ct) =>
        {
            capturedRequest = req;
            capturedBody = req.Content is not null ? await req.Content.ReadAsStringAsync(ct) : null;
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(ndjson, Encoding.UTF8, "application/x-ndjson"),
            };
        });

        var config = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["HOST_CLI_BRIDGE_URL"] = "http://bridge.local:8099/",
                ["HOST_CLI_BRIDGE_TOKEN"] = "secret-bridge-token",
            })
            .Build();

        var launcher = new HttpHostClaudeProcessLauncher(
            new HttpClient(handler), config, NullLogger<HttpHostClaudeProcessLauncher>.Instance);

        var convId = Guid.NewGuid();
        var request = new PiLaunchRequest(
            Guid.NewGuid(), "architect", "You are an architect.", """{"mcpServers":{}}""",
            "http://localhost:5085", "claude-code", "claude-sonnet-4-5", ConversationId: convId);

        await using var session = await PiSession.StartAsync(
            launcher, request, NullLogger<PiSession>.Instance, CancellationToken.None);

        var streamedTokens = new List<string>();
        await session.SendAsync(
            "Design the payment loop",
            tok => { streamedTokens.Add(tok); return Task.CompletedTask; },
            CancellationToken.None);

        Assert.Equal(["Hello ", "from host CLI!"], streamedTokens);
        Assert.NotNull(capturedRequest);
        Assert.Equal("http://bridge.local:8099/v1/chat", capturedRequest!.RequestUri?.ToString());
        Assert.True(capturedRequest.Headers.TryGetValues("X-Bridge-Token", out var tokens));
        Assert.Equal("secret-bridge-token", tokens!.Single());

        using var payload = JsonDocument.Parse(capturedBody!);
        Assert.Equal("Design the payment loop", payload.RootElement.GetProperty("message").GetString());
        Assert.Equal("You are an architect.", payload.RootElement.GetProperty("system_prompt").GetString());
        Assert.Equal("claude-sonnet-4-5", payload.RootElement.GetProperty("model").GetString());
        Assert.Equal(convId.ToString(), payload.RootElement.GetProperty("conversation_id").GetString());
        Assert.Equal("http://localhost:5085", payload.RootElement.GetProperty("orchestrator_url").GetString());
    }

    [Fact]
    public async Task PiSession_WithHttpHostClaudeLauncher_SurfacesDiagnosticAndCompletes_WhenBridgeUnreachable()
    {
        var handler = new StubHttpMessageHandler((_, _) =>
            throw new HttpRequestException("Connection refused"));

        var config = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["HOST_CLI_BRIDGE_URL"] = "http://127.0.0.1:18099",
            })
            .Build();

        var launcher = new HttpHostClaudeProcessLauncher(
            new HttpClient(handler), config, NullLogger<HttpHostClaudeProcessLauncher>.Instance);

        var request = new PiLaunchRequest(
            Guid.NewGuid(), "helper", "sys", "{}", "http://localhost:5085", "local_cli", null);

        await using var session = await PiSession.StartAsync(
            launcher, request, NullLogger<PiSession>.Instance, CancellationToken.None);

        var tokens = new List<string>();
        using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(5));
        await session.SendAsync("ping", t => { tokens.Add(t); return Task.CompletedTask; }, cts.Token);

        var combined = string.Concat(tokens);
        Assert.Contains("Local CLI bridge unreachable", combined);
        Assert.Contains("Connection refused", combined);
    }

    [Fact]
    public async Task ConversationProcessManager_CompletesPendingTurnStore_WhenHostBridgeFinishesWithoutLogResponseMcp()
    {
        var ndjson = """{"type":"text_delta","text":"Direct host reply"}""" + "\n" +
                     """{"type":"done","text":"Direct host reply"}""" + "\n";

        var handler = new StubHttpMessageHandler((_, _) => Task.FromResult(
            new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(ndjson, Encoding.UTF8, "application/x-ndjson"),
            }));

        var config = new ConfigurationBuilder()
            .AddInMemoryCollection(new Dictionary<string, string?>
            {
                ["OrchestratorApiKey"] = "test-key",
                ["HOST_CLI_BRIDGE_URL"] = "http://bridge.local:8099",
            })
            .Build();

        var launcher = new HttpHostClaudeProcessLauncher(
            new HttpClient(handler), config, NullLogger<HttpHostClaudeProcessLauncher>.Instance);

        var poolSettings = Substitute.For<IProjectPoolSettingsRepository>();
        poolSettings.GetAsync(Arg.Any<Guid>(), Arg.Any<CancellationToken>())
            .Returns(new ProjectPoolSettings(4, TimeSpan.FromMinutes(5)));

        await using var pool = new PiSessionPool(launcher, poolSettings, NullLoggerFactory.Instance);
        var pendingTurnStore = new PendingTurnStore();

        var recipeDir = Directory.CreateTempSubdirectory("host-bridge-recipe-").FullName;
        try
        {
            await File.WriteAllTextAsync(Path.Combine(recipeDir, "helper.yaml"), "instructions: Help the user.\n");
            var piOpts = new PiConversationOptions
            {
                RecipesDirectory = recipeDir,
                RoleRecipeFiles = new Dictionary<string, string> { ["helper"] = "helper" },
            };

            var convRepo = Substitute.For<IConversationRepository>();
            convRepo.GetMessagesAsync(Arg.Any<Guid>(), Arg.Any<CancellationToken>())
                .Returns(new List<ConversationMessage>());


            var cpm = new ConversationProcessManager(
                Options.Create(piOpts),
                Substitute.For<IProjectRepository>(),
                Substitute.For<ITaskRepository>(),
                convRepo,
                Substitute.For<IAgentConfigClient>(),
                new McpConfigGenerator(Options.Create(piOpts), config),
                pool,
                NullLogger<ConversationProcessManager>.Instance,
                pendingTurnStore);

            var convId = Guid.NewGuid();
            await cpm.EnsureStartedAsync(
                Guid.Empty, "helper", convId, "http://localhost:5085", null, CancellationToken.None,
                providerOverride: "local_cli");

            using var cts = new CancellationTokenSource(TimeSpan.FromSeconds(5));
            var waitTask = pendingTurnStore.WaitAsync(convId, timeoutSeconds: 5, cts.Token);
            await cpm.SendMessageAsync(Guid.Empty, "helper", "What is a gate?", cts.Token);

            var turnResult = await waitTask;
            Assert.Equal("Direct host reply", turnResult.Response);
        }
        finally
        {
            Directory.Delete(recipeDir, recursive: true);
        }
    }

    private sealed class StubHttpMessageHandler(
        Func<HttpRequestMessage, CancellationToken, Task<HttpResponseMessage>> responder) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
            => responder(request, cancellationToken);
    }
}
