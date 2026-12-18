using CSharpFunctionalExtensions;
using Dapper;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Npgsql;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Verifies that the PI pool reuses a single process across multiple sends to
/// the same (projectId, role) pair, and that both turns run without a
/// second launch.
/// </summary>
public sealed class PiPoolE2ETests : IClassFixture<PostgresFixture>
{
    private readonly PostgresFixture _fixture;

    static PiPoolE2ETests()
    {
        DapperSetup.Configure();
        DefaultTypeMap.MatchNamesWithUnderscores = true;
    }

    public PiPoolE2ETests(PostgresFixture fixture) => _fixture = fixture;

    [Fact]
    public async Task SendMessageTwice_PoolReusesProcess()
    {
        var (projectId, conversationId) = await SeedProjectAndConversationAsync();
        var recipeDir = CreateRecipeDir();
        var fakeLauncher = new FakePiProcessLauncher();

        await using var factory = _fixture
            .StartApi()
            .WithWebHostBuilder(builder => builder.ConfigureTestServices(services =>
            {
                ReplaceLauncher(services, fakeLauncher);
                ReplaceAgentConfigClient(services);
                OverridePiOptions(services, recipeDir);
            }));

        var cpm = factory.Services.GetRequiredService<IConversationProcessManager>();
        await cpm.EnsureStartedAsync(
            projectId, "helper", conversationId,
            orchestratorUrl: "http://localhost",
            onToken: null,
            CancellationToken.None);

        // SendMessageAsync is fire-and-forget, and the fake agent ends each turn at once. We send the second message after giving the first
        // background turn time to claim the pool slot, ensuring the pool reuse assertion
        // is meaningful (not a race between two concurrent launchers).
        await cpm.SendMessageAsync(projectId, "helper", "hello", CancellationToken.None);
        await PollForLaunchAsync(fakeLauncher, expectedLaunches: 1);
        await cpm.SendMessageAsync(projectId, "helper", "world", CancellationToken.None);

        await Task.Delay(500); // let the second background turn reach the pool before counting launches

        // Both sends must have used the same session — only one process launch.
        Assert.Equal(1, fakeLauncher.Launches.Count);
    }

    // ── Seeding ──────────────────────────────────────────────────────────────

    private async Task<(Guid projectId, Guid conversationId)> SeedProjectAndConversationAsync()
    {
        var projectId = Guid.NewGuid();
        var conversationId = Guid.NewGuid();

        await using var conn = new NpgsqlConnection(_fixture.ConnectionString);
        await conn.OpenAsync();
        await conn.ExecuteAsync(
            "INSERT INTO projects (id, name) VALUES (@id, @name)",
            new { id = projectId, name = $"pi-pool-e2e-{projectId:N}" });
        await conn.ExecuteAsync(
            "INSERT INTO conversations (id, project_id, agent_role) VALUES (@id, @p, @r)",
            new { id = conversationId, p = projectId, r = "helper" });

        return (projectId, conversationId);
    }

    // ── Recipe fixture ───────────────────────────────────────────────────────

    /// <summary>
    /// Creates a minimal recipe YAML in a temp directory so RenderSystemPrompt
    /// does not need the production factory/recipes path.
    /// </summary>
    private static string CreateRecipeDir()
    {
        var dir = Path.Combine(Path.GetTempPath(), $"pi-e2e-recipes-{Guid.NewGuid():N}");
        Directory.CreateDirectory(dir);
        File.WriteAllText(Path.Combine(dir, "helper.yaml"),
            "instructions: You are a test analyst.\n");
        return dir;
    }

    // ── DI overrides ─────────────────────────────────────────────────────────

    private static void ReplaceLauncher(IServiceCollection services, FakePiProcessLauncher fake)
    {
        var descriptor = services.SingleOrDefault(d => d.ServiceType == typeof(IPiProcessLauncher));
        if (descriptor is not null) services.Remove(descriptor);
        services.AddSingleton<IPiProcessLauncher>(fake);
    }

    private static void ReplaceAgentConfigClient(IServiceCollection services)
    {
        // Remove the HttpClient-backed registration — it points to a live context service.
        var descriptor = services.SingleOrDefault(d => d.ServiceType == typeof(IAgentConfigClient));
        if (descriptor is not null) services.Remove(descriptor);
        services.AddSingleton<IAgentConfigClient>(new StubAgentConfigClient());
    }

    private static void OverridePiOptions(IServiceCollection services, string recipeDir)
    {
        // Wire helper → helper recipe stem and point at the temp dir.
        services.Configure<FactoryOrchestrator.Infrastructure.PiConversationOptions>(opts =>
        {
            opts.RecipesDirectory = recipeDir;
            opts.RoleRecipeFiles["helper"] = "helper";
        });
    }

    // ── Polling helpers ──────────────────────────────────────────────────────

    /// <summary>
    /// Waits until the fake launcher records the expected number of launches.
    /// Guards against the second SendMessageAsync racing ahead of the first background
    /// turn claiming the pool slot.
    /// </summary>
    private static async Task PollForLaunchAsync(FakePiProcessLauncher launcher, int expectedLaunches)
    {
        var deadline = DateTime.UtcNow.AddSeconds(5);
        while (DateTime.UtcNow < deadline && launcher.Launches.Count < expectedLaunches)
            await Task.Delay(50);
    }

    // ── Inner stubs ───────────────────────────────────────────────────────────

    private sealed class StubAgentConfigClient : IAgentConfigClient
    {
        private static readonly AgentRoleConfig _config = new(
            Role: "helper",
            DisplayName: "Grill Analyst",
            SystemPrompt: "You are a test analyst.",
            AllowedMcpServers: [],
            Model: "claude-3-5-sonnet",
            MaxTokens: 1024,
            TimeoutSeconds: 30,
            IsActive: true,
            TriggerConfig: new Dictionary<string, bool>(),
            // appsettings.Development.json runs "helper" in a Docker image, and the turn refuses to
            // launch a docker role that has no model provider bound. A null provider here fails
            // every turn before the pool is reached, so the launch count is 0 for the wrong reason.
            Provider: new ProviderConfig(
                Id: "test-provider",
                AgentProvider: "openai",
                EnvVars: new Dictionary<string, string>(),
                AvailableModels: [new ProviderModelInfo("claude-3-5-sonnet", 8192)]));

        public Task<AgentRoleConfig?> GetRoleConfigAsync(string role, CancellationToken ct = default) =>
            Task.FromResult<AgentRoleConfig?>(_config);

        public Task<IReadOnlyList<AgentRoleConfig>> ListRoleConfigsAsync(CancellationToken ct = default) =>
            Task.FromResult<IReadOnlyList<AgentRoleConfig>>([_config]);
    }
}
