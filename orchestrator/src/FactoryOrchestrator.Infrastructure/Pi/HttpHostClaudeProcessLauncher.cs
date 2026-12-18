using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure.Pi;

/// <summary>
/// Adapts the host-local Claude bridge (<c>POST /v1/chat</c> NDJSON stream) into an
/// in-memory <see cref="IPiProcessHandle"/> speaking the JSONL RPC contract expected by
/// <see cref="PiSession"/>.
/// </summary>
public sealed class HttpHostClaudeProcessLauncher(
    HttpClient httpClient,
    IConfiguration configuration,
    ILogger<HttpHostClaudeProcessLauncher> logger) : IPiProcessLauncher
{
    public const string DefaultBridgeUrl = "http://host.docker.internal:8099";
    public const string BridgeTokenHeader = "X-Bridge-Token";
    internal static readonly UTF8Encoding Utf8NoBom = new(encoderShouldEmitUTF8Identifier: false);

    public Task<IPiProcessHandle> LaunchAsync(PiLaunchRequest request, CancellationToken ct)
    {
        var bridgeUrl = ResolveBridgeUrl();
        var bridgeToken = ResolveBridgeToken();
        logger.LogDebug(
            "Launching host CLI bridge handle for project={ProjectId} role={Role} url={BridgeUrl}",
            request.ProjectId, request.Role, bridgeUrl);

        IPiProcessHandle handle = new HostClaudeBridgePipeHandle(
            httpClient, request, bridgeUrl, bridgeToken, logger);
        return Task.FromResult(handle);
    }

    internal static HttpRequestMessage BuildChatRequest(
        PiLaunchRequest request, string bridgeUrl, string bridgeToken, string message)
    {
        var payload = new
        {
            message,
            system_prompt = request.SystemPrompt,
            model = request.Model,
            mcp_json = request.McpJson,
            conversation_id = request.ConversationId?.ToString(),
            orchestrator_url = request.OrchestratorUrl,
        };
        var httpReq = new HttpRequestMessage(HttpMethod.Post, $"{bridgeUrl}/v1/chat")
        {
            Content = new StringContent(JsonSerializer.Serialize(payload), Utf8NoBom, "application/json"),
        };
        httpReq.Headers.TryAddWithoutValidation(BridgeTokenHeader, bridgeToken);
        return httpReq;
    }

    internal static bool TryExtractPrompt(string line, out string message)
    {
        message = string.Empty;
        try
        {
            using var doc = JsonDocument.Parse(line);
            var root = doc.RootElement;
            if (!root.TryGetProperty("type", out var t) || t.GetString() != "prompt") return false;
            message = root.TryGetProperty("message", out var m) ? m.GetString() ?? string.Empty : string.Empty;
            return true;
        }
        catch (JsonException) { return false; }
    }

    private string ResolveBridgeUrl() =>
        (configuration["HOST_CLI_BRIDGE_URL"]
         ?? configuration["LocalClaudeBridge:Url"]
         ?? Environment.GetEnvironmentVariable("HOST_CLI_BRIDGE_URL")
         ?? DefaultBridgeUrl).TrimEnd('/');

    private string ResolveBridgeToken() =>
        configuration["HOST_CLI_BRIDGE_TOKEN"]
        ?? configuration["LocalClaudeBridge:Token"]
        ?? Environment.GetEnvironmentVariable("HOST_CLI_BRIDGE_TOKEN")
        ?? string.Empty;
}
