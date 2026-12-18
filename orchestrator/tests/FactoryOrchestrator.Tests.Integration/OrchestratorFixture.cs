using System.Text.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Integration.Fakes;
using Microsoft.AspNetCore.Mvc.Testing;
using Microsoft.AspNetCore.TestHost;
using Microsoft.Extensions.DependencyInjection;
using Testcontainers.PostgreSql;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>Shared JSON options matching the server's AddJsonOptions configuration.</summary>
public static class TestJson
{
    public static readonly JsonSerializerOptions Options = new()
    {
        Converters = { new JsonStringEnumConverter() },
        PropertyNameCaseInsensitive = true,
    };
}

/// <summary>
/// Shared fixture: one Postgres container + one WebApplicationFactory per test class.
/// Uses InMemoryEventBus (no Redis connection string → default).
/// ITaskRunStarter is replaced with FakeTaskRunStarter, and IPinResolver/IPinSource are stubbed.
/// </summary>
public sealed class OrchestratorFixture : IAsyncLifetime
{
    private readonly PostgreSqlContainer _postgres = new PostgreSqlBuilder()
        .WithDatabase("factory_orchestrator")
        .WithUsername("postgres")
        .WithPassword("postgres")
        .Build();

    public WebApplicationFactory<Program> Factory { get; private set; } = null!;

    /// <summary>
    /// Unauthenticated client. Use this for endpoints that are <c>[AllowAnonymous]</c>
    /// or that perform their own request authentication (webhook signatures).
    /// </summary>
    public HttpClient Client => Factory.CreateClient();

    /// <summary>
    /// Resolves a service from the running app's DI container. Lets controller
    /// tests assert on persisted state without a second connection string.
    /// </summary>
    public T GetService<T>() where T : notnull => Factory.Services.GetRequiredService<T>();

    /// <summary>
    /// Creates an HttpClient pre-loaded with the test API key. Every test that
    /// hits an authenticated endpoint should use this — only ApiKeyAuthTests
    /// intentionally bypasses it to verify the gate.
    /// </summary>
    public HttpClient CreateAuthenticatedClient()
    {
        var client = Factory.CreateClient();
        client.DefaultRequestHeaders.Add("X-Api-Key", TestHostDefaults.ApiKey);
        return client;
    }

    public async Task InitializeAsync()
    {
        await _postgres.StartAsync();

        Factory = new WebApplicationFactory<Program>()
            .WithWebHostBuilder(builder =>
            {
                builder.ApplyCoreSettings(_postgres.GetConnectionString())
                       .ApplyPlaceholders();
                builder.UseSetting("Scheduler:PollingIntervalSeconds", "1");
                builder.UseSetting("Scheduler:MaxConcurrency", "4");
                builder.UseSetting("Monitor:LeaseRecoveryIntervalSeconds", "999"); // effectively disabled for E2E tests
                builder.UseSetting("Monitor:GateCheckIntervalSeconds", "999");

                builder.ConfigureTestServices(services =>
                {
                    // Swap TaskRunStarter with FakeTaskRunStarter so the scheduler
                    // creates queued DB runs and fires synthetic completion events.
                    var wfDesc = services.SingleOrDefault(d => d.ServiceType == typeof(ITaskRunStarter));
                    if (wfDesc is not null) services.Remove(wfDesc);
                    services.AddSingleton<FakeTaskRunStarter>();
                    services.AddSingleton<ITaskRunStarter>(sp => sp.GetRequiredService<FakeTaskRunStarter>());

                    var pinResolverDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IPinResolver));
                    if (pinResolverDesc is not null) services.Remove(pinResolverDesc);
                    services.AddSingleton<IPinResolver>(new StubPinResolver());

                    var pinSourceDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IPinSource));
                    if (pinSourceDesc is not null) services.Remove(pinSourceDesc);
                    services.AddSingleton<IPinSource, StubPinSource>();

                    // SchedulerService and EventProcessorService both moved to their own process
                    // (FactoryOrchestrator.Scheduler, fbf645dd/cbbbc147) and Program.cs no longer
                    // hosts either — production topology is two processes. This fixture boots
                    // only the Api process, so without registering them here every task submitted
                    // through the API sits Queued forever (nothing calls RunCycleAsync) and, once
                    // that seam is closed, sits Running forever (nothing consumes the run.completed
                    // / run.failed events FakeWorkflowStarter publishes to finalize task status).
                    // Host both in-proc so the test exercises the same query/queue/starter/event-bus
                    // wiring the standalone Scheduler process uses.
                    services.AddHostedService<FactoryOrchestrator.Scheduler.SchedulerService>();
                    services.AddHostedService<FactoryOrchestrator.Scheduler.EventProcessorService>();

                    // Replace the real Jira HTTP client so Jira-issues tests
                    // run without a live Jira tenant.
                    var jiraDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IJiraClient));
                    if (jiraDesc != null) services.Remove(jiraDesc);
                    services.AddSingleton<IJiraClient, FakeJiraClient>();

                    var processManagerDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IConversationProcessManager));
                    if (processManagerDesc != null) services.Remove(processManagerDesc);

                    services.AddSingleton<FakeConversationProcessManager>();
                    services.AddSingleton<IConversationProcessManager>(sp => sp.GetRequiredService<FakeConversationProcessManager>());

                    // Replace the HTTP-backed agent config client so
                    // tests don't need a live context service on localhost:8090.
                    var agentConfigDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IAgentConfigClient));
                    if (agentConfigDesc != null) services.Remove(agentConfigDesc);
                    services.AddSingleton<IAgentConfigClient>(new StubAgentConfigClient());

                    // Replace the HTTP-backed loop registry: Trigger create validates the
                    // pinned loop version and declared params against it.
                    var loopRegistryDesc = services.SingleOrDefault(d => d.ServiceType == typeof(ILoopRegistryClient));
                    if (loopRegistryDesc != null) services.Remove(loopRegistryDesc);
                    services.AddSingleton<ILoopRegistryClient>(new StubLoopRegistryClient());

                    // Replace the real GitHub client so PR-summary and comment tests
                    // never hit api.github.com — seed via GetService<FakeGitHubPrService>().
                    var gitHubPrDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IGitHubPrService));
                    if (gitHubPrDesc != null) services.Remove(gitHubPrDesc);
                    services.AddSingleton<FakeGitHubPrService>();
                    services.AddSingleton<IGitHubPrService>(sp => sp.GetRequiredService<FakeGitHubPrService>());

                    // Replace the real GitHub App credential source — it reads env vars
                    // directly (UseSetting can't reach it) and AgentContainerStalenessSweeper
                    // (a hosted service, started unconditionally) resolves it transitively via
                    // ITerminalSessionFactory at host startup.
                    var gitHubCredsDesc = services.SingleOrDefault(d => d.ServiceType == typeof(IGitHubAppCredentialSource));
                    if (gitHubCredsDesc != null) services.Remove(gitHubCredsDesc);
                    services.AddSingleton<IGitHubAppCredentialSource, FakeGitHubAppCredentialSource>();
                });
            });

        // Trigger app startup (runs migrations, starts background services)
        _ = Factory.CreateClient();
    }

    public async Task DisposeAsync()
    {
        Factory.Dispose();
        await _postgres.DisposeAsync();
    }
}

/// <summary>Serves a single published loop, sf-acceptance@4 declaring one required param, "sha".</summary>
file sealed class StubLoopRegistryClient : ILoopRegistryClient
{
    private static readonly LoopVersionInfo Published = new("sf-acceptance", 4, [new DeclaredParam("sha", true)]);

    public Task<CSharpFunctionalExtensions.Maybe<LoopVersionInfo>> GetVersionAsync(string name, int? version, CancellationToken ct) =>
        Task.FromResult(name == Published.Name && (version is null || version == Published.Version)
            ? CSharpFunctionalExtensions.Maybe.From(Published)
            : CSharpFunctionalExtensions.Maybe<LoopVersionInfo>.None);
}

/// <summary>
/// Stands in for the HTTP-backed IAgentConfigClient so integration tests don't need
/// a live context service. Returns the Workbench Copilot role config.
/// </summary>
file sealed class StubAgentConfigClient : IAgentConfigClient
{
    private static readonly IReadOnlyList<AgentRoleConfig> _roles =
    [
        MakeRole("helper", new()),
    ];

    public Task<AgentRoleConfig?> GetRoleConfigAsync(string role, CancellationToken ct = default) =>
        Task.FromResult(_roles.FirstOrDefault(r => r.Role == role));

    public Task<IReadOnlyList<AgentRoleConfig>> ListRoleConfigsAsync(CancellationToken ct = default) =>
        Task.FromResult(_roles);

    private static AgentRoleConfig MakeRole(string role, Dictionary<string, bool> triggers) => new(
        Role: role,
        DisplayName: role,
        SystemPrompt: $"You are the {role}.",
        AllowedMcpServers: [],
        Model: "claude-3-5-sonnet",
        MaxTokens: 1024,
        TimeoutSeconds: 30,
        IsActive: true,
        TriggerConfig: triggers,
        Provider: null);
}
