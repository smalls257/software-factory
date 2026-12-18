using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure;

/// <summary>
/// HTTP and WebSocket adapter to the developer's host-local CLI runtime bridge
/// (<c>GET /v1/health</c> and <c>WS /v1/pty</c>).
/// </summary>
public sealed class HttpLocalRuntimeBridge(
    HttpClient httpClient,
    IConfiguration configuration,
    ILogger<HttpLocalRuntimeBridge> logger,
    Func<ClientWebSocket>? webSocketFactory = null) : ILocalRuntimeBridge
{
    public const string DefaultBridgeUrl = "http://host.docker.internal:8099";
    public const string BridgeTokenHeader = "X-Bridge-Token";
    private static readonly TimeSpan HealthTimeout = TimeSpan.FromMilliseconds(2500);

    public async Task<LocalRuntimeHealth> GetHealthAsync(CancellationToken ct = default)
    {
        var bridgeUrl = ResolveBridgeUrl();
        var bridgeToken = ResolveBridgeToken();
        logger.LogDebug("Probing local runtime bridge health at {BridgeUrl}", bridgeUrl);

        using var timeoutCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        timeoutCts.CancelAfter(HealthTimeout);

        try
        {
            using var req = new HttpRequestMessage(HttpMethod.Get, $"{bridgeUrl}/v1/health");
            req.Headers.TryAddWithoutValidation(BridgeTokenHeader, bridgeToken);
            using var resp = await httpClient.SendAsync(req, HttpCompletionOption.ResponseHeadersRead, timeoutCts.Token);
            if (!resp.IsSuccessStatusCode)
            {
                logger.LogInformation("Local runtime bridge returned HTTP {StatusCode} at {BridgeUrl}",
                    (int)resp.StatusCode, bridgeUrl);
                return new LocalRuntimeHealth(false, false, null, bridgeUrl);
            }

            var json = await resp.Content.ReadAsStringAsync(timeoutCts.Token);
            return ParseHealthResponse(json, bridgeUrl);
        }
        catch (HttpRequestException ex)
        {
            logger.LogDebug(ex, "Local runtime bridge unreachable at {BridgeUrl}", bridgeUrl);
            return new LocalRuntimeHealth(false, false, null, bridgeUrl);
        }
        catch (OperationCanceledException) when (!ct.IsCancellationRequested)
        {
            logger.LogDebug("Local runtime bridge probe timed out at {BridgeUrl}", bridgeUrl);
            return new LocalRuntimeHealth(false, false, null, bridgeUrl);
        }
        catch (JsonException ex)
        {
            logger.LogInformation(ex, "Local runtime bridge returned malformed health JSON at {BridgeUrl}", bridgeUrl);
            return new LocalRuntimeHealth(false, false, null, bridgeUrl);
        }
    }

    public async Task RelayPtyAsync(WebSocket browserSocket, int cols, int rows, CancellationToken ct = default)
    {
        var bridgeUrl = ResolveBridgeUrl();
        var bridgeToken = ResolveBridgeToken();
        var wsUri = BuildPtyUri(bridgeUrl, cols, rows);
        logger.LogDebug("Opening PTY WebSocket relay to {BridgeUrl} cols={Cols} rows={Rows}", bridgeUrl, cols, rows);

        using var bridgeSocket = webSocketFactory?.Invoke() ?? new ClientWebSocket();
        bridgeSocket.Options.SetRequestHeader(BridgeTokenHeader, bridgeToken);

        if (!await TryConnectBridgeAsync(bridgeSocket, wsUri, browserSocket, bridgeUrl, ct))
            return;

        using var linkedCts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        var browserToBridge = PumpFramesAsync(browserSocket, bridgeSocket, linkedCts.Token);
        var bridgeToBrowser = PumpFramesAsync(bridgeSocket, browserSocket, linkedCts.Token);

        await Task.WhenAny(browserToBridge, bridgeToBrowser);
        await linkedCts.CancelAsync();
        await Task.WhenAll(browserToBridge, bridgeToBrowser);

        await CloseQuietlyAsync(bridgeSocket);
        await CloseQuietlyAsync(browserSocket);
    }

    private static LocalRuntimeHealth ParseHealthResponse(string json, string bridgeUrl)
    {
        using var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        var status = root.TryGetProperty("status", out var s) ? s.GetString() : null;
        var connected = root.TryGetProperty("connected", out var c) && c.ValueKind is JsonValueKind.True or JsonValueKind.False
            ? c.GetBoolean()
            : string.Equals(status, "ok", StringComparison.OrdinalIgnoreCase);
        var cliInstalled = connected && !string.Equals(status, "missing_binary", StringComparison.OrdinalIgnoreCase);
        var version = root.TryGetProperty("version", out var v) ? v.GetString() : null;
        return new LocalRuntimeHealth(true, cliInstalled, version, bridgeUrl);
    }

    private async Task<bool> TryConnectBridgeAsync(
        ClientWebSocket bridgeSocket, Uri wsUri, WebSocket browserSocket, string bridgeUrl, CancellationToken ct)
    {
        try
        {
            await bridgeSocket.ConnectAsync(wsUri, ct);
            return true;
        }
        catch (WebSocketException ex)
        {
            logger.LogWarning(ex, "Failed to connect PTY relay to host bridge at {BridgeUrl}", bridgeUrl);
            var msg = Encoding.UTF8.GetBytes($"\r\n[Local CLI bridge unreachable at {bridgeUrl}. Run scripts/local_claude_bridge.py on host.]\r\n");
            if (browserSocket.State == WebSocketState.Open)
                await browserSocket.SendAsync(msg, WebSocketMessageType.Binary, true, CancellationToken.None);
            await CloseQuietlyAsync(browserSocket, WebSocketCloseStatus.EndpointUnavailable, "bridge unreachable");
            return false;
        }
    }

    private static async Task PumpFramesAsync(WebSocket source, WebSocket destination, CancellationToken ct)
    {
        var buffer = new byte[8192];
        try
        {
            while (!ct.IsCancellationRequested && source.State == WebSocketState.Open && destination.State == WebSocketState.Open)
            {
                var result = await source.ReceiveAsync(buffer, ct);
                if (result.MessageType == WebSocketMessageType.Close) break;
                await destination.SendAsync(buffer.AsMemory(0, result.Count), result.MessageType, result.EndOfMessage, ct);
            }
        }
        catch (OperationCanceledException) { /* peer closed */ }
        catch (WebSocketException) { /* peer disconnected */ }
    }

    private static async Task CloseQuietlyAsync(
        WebSocket socket,
        WebSocketCloseStatus status = WebSocketCloseStatus.NormalClosure,
        string reason = "session ended")
    {
        if (socket.State is not (WebSocketState.Open or WebSocketState.CloseReceived)) return;
        try { await socket.CloseAsync(status, reason, CancellationToken.None); }
        catch (WebSocketException) { /* already closed */ }
    }

    private static Uri BuildPtyUri(string bridgeUrl, int cols, int rows)
    {
        var wsBase = bridgeUrl.StartsWith("https://", StringComparison.OrdinalIgnoreCase)
            ? "wss://" + bridgeUrl["https://".Length..]
            : bridgeUrl.StartsWith("http://", StringComparison.OrdinalIgnoreCase)
                ? "ws://" + bridgeUrl["http://".Length..]
                : bridgeUrl;
        return new Uri($"{wsBase}/v1/pty?cols={cols}&rows={rows}");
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
