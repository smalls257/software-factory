using Microsoft.Extensions.DependencyInjection.Extensions;
using FactoryOrchestrator.Api.Hubs;
using FactoryOrchestrator.Infrastructure.Events.Hubs;
using Npgsql;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Application.Projects;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Application.Tasks;
using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Core.Events;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure;
using FactoryOrchestrator.Infrastructure.Composition;
using FactoryOrchestrator.Infrastructure.ProcessBuilders;
using FactoryOrchestrator.Infrastructure.Events;
using FactoryOrchestrator.Infrastructure.Jira;
using FactoryOrchestrator.Infrastructure.Pi;
using FactoryOrchestrator.Infrastructure.Persistence;
using FactoryOrchestrator.Infrastructure.GitHub;
using ActivityLogger = FactoryOrchestrator.Infrastructure.Persistence.ActivityLogger;
using StackExchange.Redis;
using Microsoft.Extensions.Options;

var builder = WebApplication.CreateBuilder(args);

// ── Load .env file from the factory working directory ────────────────────────
var factoryWorkingDir = builder.Configuration["ConversationAgent:WorkingDirectory"]
    ?? "";
var dotEnvPath = Path.Combine(factoryWorkingDir, ".env");
if (File.Exists(dotEnvPath))
    // clobberExistingVars: false — the container's real env (docker-compose `environment:`)
    // is authoritative. The .env file fills holes for dev runs outside Docker but must
    // never overwrite container-resolved paths (e.g. GITHUB_APP_PRIVATE_KEY_PATH, which
    // differs between host and container filesystems).
    DotNetEnv.Env.Load(dotEnvPath, new DotNetEnv.LoadOptions(setEnvVars: true, clobberExistingVars: false));

// ── Placeholder guard — fail fast if any __SET_*__ value survived resolution ─
// Environment variables (or the .env above) must supply all host-specific paths
// before the app starts. Silently running with a placeholder path would cause
// mysterious launch failures downstream instead of a clear startup error.
foreach (var kvp in builder.Configuration.AsEnumerable())
{
    if (kvp.Value is string s && s.StartsWith("__SET_") && s.EndsWith("__"))
    {
        throw new InvalidOperationException(
            $"Configuration key '{kvp.Key}' is unset (placeholder '{s}'). " +
            $"Set via environment variable or .env. See .env.example.");
    }
}

// ── Configuration ────────────────────────────────────────────────────────────
var connectionString = builder.Configuration.GetConnectionString("Factory")
    ?? throw new InvalidOperationException("ConnectionStrings:Factory is required");

// OrchestratorApiKey is the static shared secret for X-Api-Key. Missing key would
// cause every request to 401 silently — fail loud at startup instead.
if (string.IsNullOrEmpty(builder.Configuration["OrchestratorApiKey"]))
{
    throw new InvalidOperationException(
        "OrchestratorApiKey is required. Set via environment variable or .env. See .env.example.");
}

WebhookSecretPolicy.RefuseStartupWithPlaceholders(builder.Configuration);
builder.Services.Configure<SchedulerOptions>(builder.Configuration.GetSection("Scheduler"));
builder.Services.Configure<MonitorOptions>(builder.Configuration.GetSection("Monitor"));
builder.Services.Configure<JiraOptions>(builder.Configuration.GetSection("Jira"));

// ── Persistence (Dapper + Postgres) ──────────────────────────────────────────
// AddFactoryDataSource configures Dapper's snake_case column mapping and type handlers as
// part of registering the data source, so every host that wires up repositories gets it by
// construction instead of relying on a separate DapperSetup.Configure() call to be remembered.
builder.Services.AddFactoryDataSource(connectionString);

builder.Services.AddSingleton<TaskRepository>(sp => new TaskRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<ITaskRepository>(sp => sp.GetRequiredService<TaskRepository>());
builder.Services.AddSingleton<ITaskQueueQuery>(sp => sp.GetRequiredService<TaskRepository>());
builder.Services.AddSingleton<ITaskDependencyGraph>(sp => sp.GetRequiredService<TaskRepository>());
builder.Services.AddSingleton<ITaskProjectAssignment>(sp => sp.GetRequiredService<TaskRepository>());
builder.Services.AddSingleton<ITaskLookup>(sp => sp.GetRequiredService<TaskRepository>());
builder.Services.AddSingleton<ITaskClaim>(sp => sp.GetRequiredService<TaskRepository>());
builder.Services.AddSingleton<ITaskQueue>(sp => new TaskQueue(
    sp.GetRequiredService<NpgsqlDataSource>(),
    sp.GetRequiredService<IOptions<SchedulerOptions>>(),
    sp.GetRequiredService<ILogger<TaskQueue>>()));
builder.Services.AddSingleton<IRunRepository>(sp => new RunRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<ITaskRunLookup>(sp => new RunRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IProjectRepository>(sp => new ProjectRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IConversationRepository>(sp => new ConversationRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IRunOutputRepository>(sp => new RunOutputRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IFactorySettingsRepository>(sp => new FactorySettingsRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IAttentionRepository>(sp => new AttentionRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IQualityRepository>(sp => new QualityRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IWebhookEventRepository>(sp => new WebhookEventRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IWebhookReplayLedger>(sp => new WebhookReplayLedger(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<ITriggerRepository>(sp => new TriggerRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<ITriggerFiringRepository>(sp => new TriggerFiringRepository(sp.GetRequiredService<NpgsqlDataSource>()));
builder.Services.AddSingleton<IWebhookReceiptRepository>(sp => new WebhookReceiptRepository(sp.GetRequiredService<NpgsqlDataSource>()));

var jiraEnabled = builder.Configuration.GetValue<bool>("Jira:Enabled");
if (jiraEnabled)
{
    var missingJiraSettings = JiraOptionsCheck.MissingRequiredSettings(builder.Configuration.GetSection("Jira").Get<JiraOptions>() ?? new JiraOptions());
    if (missingJiraSettings.Count > 0)
        throw new InvalidOperationException($"Jira is enabled but these settings are missing: {string.Join(", ", missingJiraSettings)}. Set them, or turn Jira off with JIRA_ENABLED=false");
    var jiraToken = Environment.GetEnvironmentVariable("JIRA_API_TOKEN")
                    ?? throw new InvalidOperationException("JIRA_API_TOKEN required when Jira is enabled");
    builder.Services.AddSingleton<IJiraAuthProvider>(sp =>
        new TokenAuthProvider(sp.GetRequiredService<IOptions<JiraOptions>>(), jiraToken));
    builder.Services.AddHttpClient<IJiraClient, JiraRestClient>((sp, client) =>
    {
        var opts = sp.GetRequiredService<IOptions<JiraOptions>>().Value;
        client.BaseAddress = new Uri(opts.BaseUrl);
    });
    builder.Services.AddSingleton<ITaskSource>(sp =>
        new JiraTaskSource(
            new InternalTaskSource(sp.GetRequiredService<ITaskRepository>()),
            sp.GetRequiredService<IJiraClient>(),
            sp.GetRequiredService<ITaskRepository>(),
            sp.GetRequiredService<IOptions<JiraOptions>>(),
            sp.GetRequiredService<ILogger<JiraTaskSource>>()));
}
else
{
    builder.Services.AddSingleton<ITaskSource>(sp =>
        new InternalTaskSource(sp.GetRequiredService<ITaskRepository>()));
    builder.Services.AddHttpClient<IJiraClient, JiraRestClient>((sp, client) =>
    {
        var opts = sp.GetRequiredService<IOptions<JiraOptions>>().Value;
        if (!string.IsNullOrEmpty(opts.BaseUrl))
            client.BaseAddress = new Uri(opts.BaseUrl);
    });
    var jiraToken = Environment.GetEnvironmentVariable("JIRA_API_TOKEN");
    if (jiraToken is not null)
    {
        builder.Services.AddSingleton<IJiraAuthProvider>(sp =>
            new TokenAuthProvider(sp.GetRequiredService<IOptions<JiraOptions>>(), jiraToken));
    }
    else
    {
        builder.Services.AddSingleton<IJiraAuthProvider, NoOpJiraAuthProvider>();
    }
}

// ── Event Bus ─────────────────────────────────────────────────────────────────
// Default: InMemoryEventBus — no Redis needed for local dev.
// Set ConnectionStrings:Redis to enable RedisStreamsEventBus.
var redisConnectionString = builder.Configuration.GetConnectionString("Redis");
if (!string.IsNullOrEmpty(redisConnectionString))
{
    builder.Services.AddSingleton<IConnectionMultiplexer>(
        _ => ConnectionMultiplexer.Connect(redisConnectionString));
    builder.Services.AddSingleton<IEventBus, RedisStreamsEventBus>();
}
else
{
    builder.Services.AddSingleton<IEventBus, InMemoryEventBus>();
}

// ── Persistent Conversation Process Architecture ─────────────────────────────────────────────
// PendingTurnStore: bridges log_response MCP tool → awaiting SendHelperMessage handler via TCS
// ConversationProcessManager: delegates to PiSessionPool for pooled, long-lived pi processes
builder.Services.Configure<PiConversationOptions>(builder.Configuration.GetSection("ConversationAgent"));
builder.Services.AddSingleton<IPendingTurnStore, PendingTurnStore>();
builder.Services.AddSingleton<IMcpConfigGenerator, McpConfigGenerator>();
builder.Services.AddSingleton<IProjectPoolSettingsRepository, FactoryOrchestrator.Infrastructure.Persistence.ProjectPoolSettingsRepository>();
builder.Services.AddHttpClient("LocalClaudeBridge", client =>
{
    client.Timeout = TimeSpan.FromMinutes(10);
});
builder.Services.AddSingleton<FactoryOrchestrator.Infrastructure.Pi.ProcessPiLauncher>();
builder.Services.AddSingleton<FactoryOrchestrator.Infrastructure.Pi.HttpHostClaudeProcessLauncher>(sp =>
    new FactoryOrchestrator.Infrastructure.Pi.HttpHostClaudeProcessLauncher(
        sp.GetRequiredService<IHttpClientFactory>().CreateClient("LocalClaudeBridge"),
        sp.GetRequiredService<IConfiguration>(),
        sp.GetRequiredService<ILogger<FactoryOrchestrator.Infrastructure.Pi.HttpHostClaudeProcessLauncher>>()));
builder.Services.AddSingleton<IPiProcessLauncher>(sp =>
    new FactoryOrchestrator.Infrastructure.Pi.ProcessRoutingPiLauncher(
        sp.GetRequiredService<FactoryOrchestrator.Infrastructure.Pi.ProcessPiLauncher>(),
        sp.GetRequiredService<FactoryOrchestrator.Infrastructure.Pi.HttpHostClaudeProcessLauncher>(),
        sp.GetRequiredService<IFactorySettingsRepository>(),
        sp.GetRequiredService<ILogger<FactoryOrchestrator.Infrastructure.Pi.ProcessRoutingPiLauncher>>()));
builder.Services.AddSingleton<ILocalRuntimeBridge>(sp =>
    new FactoryOrchestrator.Infrastructure.HttpLocalRuntimeBridge(
        sp.GetRequiredService<IHttpClientFactory>().CreateClient("LocalClaudeBridge"),
        sp.GetRequiredService<IConfiguration>(),
        sp.GetRequiredService<ILogger<FactoryOrchestrator.Infrastructure.HttpLocalRuntimeBridge>>()));
builder.Services.AddSingleton<IPiSessionPool, FactoryOrchestrator.Infrastructure.Pi.PiSessionPool>();
builder.Services.AddHostedService<FactoryOrchestrator.Infrastructure.Pi.PiSessionReaper>();
builder.Services.AddSingleton<IConversationProcessManager, ConversationProcessManager>();
builder.Services.AddSingleton<ITerminalSessionFactory, FactoryOrchestrator.Infrastructure.ProcessBuilders.TerminalSessionFactory>();

// ── Agent Container Staleness Sweep ──────────────────────────────────────────────────────────
// Reclaims factory.agent=true containers whose owning WebSocket died abnormally (socket drop,
// closed tab, orchestrator restart mid-session). The worker sandbox sweep can't see these --
// different label -- so this is their only reclaim path. See AgentContainerStalenessSweeper.
builder.Services.Configure<AgentContainerSweepOptions>(builder.Configuration.GetSection("AgentContainerSweep"));
builder.Services.AddSingleton<IActiveAgentContainerRegistry, FactoryOrchestrator.Infrastructure.ProcessBuilders.ActiveAgentContainerRegistry>();
builder.Services.AddHostedService<FactoryOrchestrator.Infrastructure.ProcessBuilders.AgentContainerStalenessSweeper>();

// ── Agent Config Client (fetches role definitions from context service) ────────
var contextServiceUrl = builder.Configuration["ContextServiceUrl"] ?? "http://localhost:8090";
builder.Services.AddTransient<FactoryOrchestrator.Infrastructure.Security.ContextServiceApiKeyHandler>();
builder.Services.AddMemoryCache();
builder.Services.AddHttpClient<IAgentConfigClient, ContextServiceAgentConfigClient>(client =>
{
    client.BaseAddress = new Uri(contextServiceUrl);
    client.Timeout = TimeSpan.FromSeconds(5);
})
.AddHttpMessageHandler<FactoryOrchestrator.Infrastructure.Security.ContextServiceApiKeyHandler>();

// ── Pin Client + Resolver (cuts+compiles Pins for `loop@version` submissions) ──
// /pins sits behind the default-deny X-Api-Key middleware (not on the public allowlist),
// so it needs the same handler as every other authenticated context-service call.
builder.Services.AddHttpClient<FactoryOrchestrator.Infrastructure.Composition.IPinClient,
    FactoryOrchestrator.Infrastructure.Composition.HttpPinClient>(client =>
{
    client.BaseAddress = new Uri(contextServiceUrl);
    client.Timeout = TimeSpan.FromSeconds(10);
})
.AddHttpMessageHandler<FactoryOrchestrator.Infrastructure.Security.ContextServiceApiKeyHandler>();

builder.Services.AddHttpClient<FactoryOrchestrator.Core.Interfaces.ILoopRegistryClient,
    FactoryOrchestrator.Infrastructure.Composition.HttpLoopRegistryClient>(client =>
{
    client.BaseAddress = new Uri(contextServiceUrl);
    client.Timeout = TimeSpan.FromSeconds(10);
})
.AddHttpMessageHandler<FactoryOrchestrator.Infrastructure.Security.ContextServiceApiKeyHandler>();

// Application depends on this Core interface only -- never on IPinClient or the Pin wire DTO.
builder.Services.AddTransient<FactoryOrchestrator.Core.Interfaces.IPinResolver,
    FactoryOrchestrator.Infrastructure.Composition.PinResolver>();

// ── SignalR ───────────────────────────────────────────────────────────────────
// With Redis configured, use the StackExchange backplane so ProjectHub pushes from the
// extracted scheduler host (which runs the event-consumer) reach browsers connected here.
// Local dev without Redis keeps plain in-process SignalR.
if (!string.IsNullOrEmpty(redisConnectionString))
    builder.Services.AddSignalR().AddStackExchangeRedis(redisConnectionString);
else
    builder.Services.AddSignalR();
builder.Services.AddSingleton<ITaskStatusNotifier, SignalRTaskStatusNotifier>();

// ── Background Services ───────────────────────────────────────────────────────
builder.Services.AddHostedService<EventBridgeService>();

// ── Postgres Cycle-Lease Walker & Trigger Runtime ───────────────────────────
builder.Services.AddSingleton<ICycleLeaseRepository, PostgresCycleLeaseRepository>();
builder.Services.AddSingleton<IWorkerReadinessStore, WorkerReadinessStore>();
builder.Services.AddSingleton<ICycleLeaseRecovery, PostgresCycleLeaseRecovery>();
builder.Services.AddSingleton<IRunControl, PostgresRunControl>();
builder.Services.AddSingleton<ITriggerRuntime, PostgresTriggerRuntime>();
builder.Services.AddSingleton<IPinSource, HttpPinSource>();
builder.Services.AddSingleton<IPrMergeProbe, GitHubPrMergeProbe>();

// ── Worker & Monitor Use-Cases ──────────────────────────────────────────────
builder.Services.AddScoped<ClaimCycleHandler>();
builder.Services.AddScoped<HeartbeatCycleHandler>();
builder.Services.AddScoped<ReportWorkerReadinessHandler>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Workers.ListWorkerReadinessHandler>();
builder.Services.AddScoped<CheckpointCycleNodeHandler>();
builder.Services.AddScoped<SuspendCycleGateHandler>();
builder.Services.AddScoped<CompleteCycleHandler>();
builder.Services.AddScoped<RecoverExpiredCycleLeasesHandler>();
builder.Services.AddScoped<ApproveMergedGatesHandler>();
builder.Services.AddScoped<ResumeUnstartedFiringsHandler>();

// ── Trigger Firing Engine ───────────────────────────────────────────────────
builder.Services.AddScoped<TriggerFiringEngine>();
builder.Services.AddScoped<IFiringEngine>(sp => sp.GetRequiredService<TriggerFiringEngine>());
builder.Services.AddScoped<IFiringStarts>(sp => sp.GetRequiredService<TriggerFiringEngine>());

// ── Task Run Starter & Cancel Cascade ───────────────────────────────────────
builder.Services.AddSingleton<ITaskRunStarter, TaskRunStarter>();
builder.Services.AddSingleton<FactoryOrchestrator.Application.Runs.IRunPlacementResolver, FactoryOrchestrator.Application.Runs.RunPlacementResolver>();
builder.Services.AddScoped<ITaskCancelCascade, TaskCancelCascade>();

// ── Monitor Clock (15s lease recovery & firing sweep, 60s PR merge & orphan) ──
builder.Services.AddHostedService<MonitorService>();

// ── Application Handlers ──────────────────────────────────────────────────────
builder.Services.AddScoped<FactoryOrchestrator.Application.Runs.SubmitRunHandler>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Runs.ISubmissionResolver, FactoryOrchestrator.Application.Runs.SubmissionResolver>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Runs.ILoopBindingResolver, FactoryOrchestrator.Application.Runs.LoopBindingResolver>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Runs.ISubmittedRunTasks, FactoryOrchestrator.Application.Runs.SubmittedRunTasks>();
builder.Services.AddScoped<FactoryOrchestrator.Core.Interfaces.ITriggeredRunSubmitter, FactoryOrchestrator.Application.Attachments.TriggeredRunSubmitter>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Attachments.ITriggerDraftValidator, FactoryOrchestrator.Application.Attachments.TriggerDraftValidator>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Attachments.CreateTriggerHandler>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Attachments.UpdateTriggerHandler>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Attachments.ChangeTriggerStateHandler>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Attachments.DeleteTriggerHandler>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Attachments.FireTriggerHandler>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Attachments.DecideApprovalHandler>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Attachments.TriggerOverviewQuery>();
builder.Services.AddScoped<FactoryOrchestrator.Application.Attachments.TriggerEventIntake>();

// ── Mediator (compile-time source generated) ──────────────────────────────────
builder.Services.AddMediator(opts => opts.ServiceLifetime = ServiceLifetime.Scoped);

// ── GitHub App authentication ─────────────────────────────────────────────────
// Singleton so the installation-token cache (JWT + per-installation token) is
// shared across all callers rather than rebuilt per request. IHttpClientFactory
// rotates the underlying handler internally, so pinning the typed client in a
// singleton is safe. GITHUB_APP_* env vars are validated on first DI resolution;
// missing vars throw at that point with a clear message rather than silently
// falling back to an unauthenticated client.
// Credential source is read once at startup and cached. Fails fast if GITHUB_APP_*
// env vars are missing — surfaces the misconfiguration immediately rather than at
// first GitHub API call.
builder.Services.AddSingleton<IGitHubAppCredentialSource, GitHubAppCredentialSource>();

builder.Services.AddHttpClient("GitHubAppTokenProvider", c =>
{
    c.BaseAddress = new Uri("https://api.github.com");
});
builder.Services.AddSingleton<GitHubAppTokenProvider>(sp =>
    new GitHubAppTokenProvider(
        sp.GetRequiredService<IHttpClientFactory>().CreateClient("GitHubAppTokenProvider"),
        sp.GetRequiredService<ILogger<GitHubAppTokenProvider>>()));
builder.Services.AddSingleton<IGitHubAppTokenProvider>(sp =>
    sp.GetRequiredService<GitHubAppTokenProvider>());

builder.Services.TryAddSingleton(TimeProvider.System);
builder.Services.AddHttpClient<GitHubTokenValidator>(c =>
{
    c.BaseAddress = new Uri("https://api.github.com");
    c.Timeout = TimeSpan.FromSeconds(5);
});
builder.Services.AddSingleton<IGitHubTokenValidator>(sp => new CachingGitHubTokenValidator(
    sp.GetRequiredService<GitHubTokenValidator>(), TimeProvider.System));

// Typed client registered against the interface: it is transient, so each scope gets a client whose
// handler IHttpClientFactory rotates. A singleton wrapper would pin one handler for the process.
builder.Services.AddHttpClient<IKeptSandboxHost, GitHubCodespaceHost>(c =>
{
    c.BaseAddress = new Uri("https://api.github.com");
    c.Timeout = TimeSpan.FromSeconds(10);
});
builder.Services.AddSingleton<IKeptSandboxStore, KeptSandboxStore>();

// ── GitHub Integration ─────────────────────────────────────────────────────────
builder.Services.AddSingleton<IGitHubApiClient>(sp => new GitHubApiClient(
    sp.GetRequiredService<IGitHubAppTokenProvider>(), GitHubApiClient.DefaultHttp));
builder.Services.AddSingleton<IGitHubRepoContents>(sp => new GitHubRepoContentsService(
    sp.GetRequiredService<IGitHubApiClient>(), sp.GetRequiredService<ILoggerFactory>().CreateLogger<GitHubRepoContentsService>()));
builder.Services.AddSingleton<IGitHubPullRequests>(sp => new GitHubPullRequestService(
    sp.GetRequiredService<IGitHubApiClient>(), sp.GetRequiredService<IGitHubRepoContents>(),
    sp.GetRequiredService<ILoggerFactory>().CreateLogger<GitHubPullRequestService>()));
builder.Services.AddSingleton<GitHubService>();
builder.Services.AddSingleton<IGitHubPrService>(sp => sp.GetRequiredService<GitHubService>());
builder.Services.AddScoped<FactoryOrchestrator.Api.Services.RunTrackerWritebackService>(sp =>
    new FactoryOrchestrator.Api.Services.RunTrackerWritebackService(
        sp.GetRequiredService<IRunRepository>(),
        sp.GetRequiredService<ITaskRepository>(),
        sp.GetRequiredService<GitHubService>(),
        sp.GetService<IJiraClient>(),
        sp.GetRequiredService<IAttentionRepository>(),
        sp.GetRequiredService<IConfiguration>(),
        sp.GetRequiredService<ILogger<FactoryOrchestrator.Api.Services.RunTrackerWritebackService>>(),
        sp.GetRequiredService<IFactorySettingsRepository>()));

// ── Activity Logger ───────────────────────────────────────────────────────────
builder.Services.AddSingleton<IActivityLogger>(sp => new ActivityLogger(sp.GetRequiredService<NpgsqlDataSource>()));

// ── Analytics ─────────────────────────────────────────────────────────────────
builder.Services.AddSingleton(sp => new FactoryOrchestrator.Infrastructure.Persistence.AnalyticsRepository(sp.GetRequiredService<NpgsqlDataSource>()));

// ── API ───────────────────────────────────────────────────────────────────────
// Wire contract is mixed across the frontend (some surfaces speak camelCase,
// some speak snake_case). A single global naming policy would silently break
// half the UI either way, so we keep ASP.NET's default (camelCase) and let
// records that the frontend reads as snake_case override per-property via
// [JsonPropertyName]. See LoopCycle for an example.
builder.Services.AddControllers()
    .AddJsonOptions(o =>
    {
        o.JsonSerializerOptions.Converters.Add(
            new System.Text.Json.Serialization.JsonStringEnumConverter());
        // Trigger bodies carry "kind" discriminators; clients do not control property order.
        o.JsonSerializerOptions.AllowOutOfOrderMetadataProperties = true;
    });
builder.Services.AddOpenApi();

// ── Auth: caller identity seam (machine key or local operator), default-deny ──
// No CORS: Studio is same-origin behind its proxy, so no cross-origin caller is ever legitimate.
FactoryOrchestrator.Api.Security.CallerIdentityRegistration.AddCallerIdentity(builder.Services, builder.Configuration);

var app = builder.Build();

// ── Migrations ────────────────────────────────────────────────────────────────
// Dapper is already configured by AddFactoryDataSource above, at service-registration time.
// The gate blocks production boot until context-service reports its ledger is
// applied, so removing the mirror DDL is safe. The test host has no context-service
// and materializes those tables via PostgresFixture, so it disables the gate the
// same way it disables the Jira token guard (see TestHostDefaults.ApplyPlaceholders).
if (builder.Configuration.GetValue("ContextService:GateMigrations", true))
{
    var gateBaseUrl = builder.Configuration["ContextServiceUrl"] ?? "http://localhost:8090";
    // Explicit per-attempt timeout: HttpClient's 100s default would let a single
    // hung attempt (e.g. peer stuck initializing its DB pool) burn most of the
    // retry budget on one try. 5s matches the timeout already used for the other
    // context-service clients (see IAgentConfigClient registration above).
    using var gateClient = new HttpClient
    {
        BaseAddress = new Uri(gateBaseUrl),
        Timeout = TimeSpan.FromSeconds(5),
    };
    // Same key + header the ContextServiceApiKeyHandler attaches to every other
    // orchestrator -> context-service call. This probe runs before DI builds the
    // app, so it can't go through that handler and sets the header directly.
    var gateApiKey = builder.Configuration["ContextServiceApiKey"];
    if (!string.IsNullOrEmpty(gateApiKey))
        gateClient.DefaultRequestHeaders.Add("X-Api-Key", gateApiKey);
    var gateLogger = app.Services.GetRequiredService<ILogger<FactoryOrchestrator.Infrastructure.UpstreamMigrationsGate>>();
    var gate = new FactoryOrchestrator.Infrastructure.UpstreamMigrationsGate(gateClient, gateLogger);
    // context-service's uvicorn lifespan (pool creation, migrations, catalog/lifecycle
    // seeding, vector store, Graphiti/FalkorDB init) runs entirely before the socket
    // binds, and this container's depends_on condition is service_started, not
    // service_healthy — so the whole cold start happens inside this retry window
    // via fast ECONNREFUSED attempts (~2s each, not the 5s timeout). 150 attempts is
    // a secondary bound; the wall-clock budget below is what actually guarantees
    // boot-block duration is a constant an operator can reason about (see
    // UpstreamMigrationsGate XML doc for why attempt-counting alone can't do that).
    // 10 minutes comfortably outlasts the ~5-minute dominant cold-start path while
    // still capping the old worst case (a hung peer, ~17.5 minutes) at a fixed ceiling.
    var gateBudgetMinutes = builder.Configuration.GetValue("ContextService:MigrationsGateBudgetMinutes", 10);
    await gate.WaitUntilAppliedAsync(
        maxAttempts: 150, delay: TimeSpan.FromSeconds(2), budget: TimeSpan.FromMinutes(gateBudgetMinutes));
}
await Migrations.ApplyAsync(connectionString);

if (app.Environment.IsDevelopment())
    app.MapOpenApi();

if (app.Environment.IsDevelopment())
    app.UseHttpsRedirection();

app.UseWebSockets();
app.UseAuthentication();   // NEW — resolves ApiKey scheme
app.UseAuthorization();    // NEW — enforces FallbackPolicy (RequireAuthenticatedUser)
app.MapControllers();
app.MapGet("/health", () => Results.Ok(new { status = "ok" }))
   .AllowAnonymous();
app.MapHub<RunHub>("/hubs/runs");
app.MapHub<ProjectHub>("/hubs/projects");

app.Run();

// Expose Program to integration test projects
public partial class Program { }
