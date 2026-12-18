using FactoryOrchestrator.Mcp.Services;
using FactoryOrchestrator.Mcp.Tools;
using Microsoft.Extensions.DependencyInjection;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;

var builder = Host.CreateApplicationBuilder(args);

// Log to stderr — stdout is reserved for MCP protocol messages
builder.Logging.AddConsole(opts =>
    opts.LogToStandardErrorThreshold = LogLevel.Warning);

// ── Configuration ─────────────────────────────────────────────────────────────
builder.Services.Configure<OrchestratorApiOptions>(
    builder.Configuration.GetSection("Orchestrator"));

// ── Services ──────────────────────────────────────────────────────────────────
builder.Services.AddHttpClient<IOrchestratorApiClient, OrchestratorApiClient>((sp, client) =>
{
    var opts = sp.GetRequiredService<Microsoft.Extensions.Options.IOptions<OrchestratorApiOptions>>().Value;
    client.BaseAddress = new Uri(opts.BaseUrl);
});

// ── MCP Server ────────────────────────────────────────────────────────────────
builder.Services
    .AddMcpServer()
    .WithStdioServerTransport()
    .WithTools<TaskTools>()
    .WithTools<RunTools>();

await builder.Build().RunAsync();
