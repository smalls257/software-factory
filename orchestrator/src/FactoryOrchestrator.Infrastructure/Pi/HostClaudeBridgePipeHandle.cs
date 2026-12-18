using System.IO.Pipelines;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure.Pi;

internal sealed class HostClaudeBridgePipeHandle : IPiProcessHandle
{
    private readonly Pipe _stdinPipe = new();
    private readonly Pipe _stdoutPipe = new();
    private readonly StreamReader _stdinReader;
    private readonly StreamWriter _stdoutWriter;
    private readonly CancellationTokenSource _cts = new();
    private readonly Task _pumpTask;
    private volatile bool _hasExited;

    public TextWriter StandardInput { get; }
    public TextReader StandardOutput { get; }
    public TextReader StandardError { get; } = StreamReader.Null;
    public bool HasExited => _hasExited;

    public HostClaudeBridgePipeHandle(
        HttpClient httpClient, PiLaunchRequest request, string bridgeUrl, string bridgeToken, ILogger logger)
    {
        var utf8 = HttpHostClaudeProcessLauncher.Utf8NoBom;
        StandardInput = new StreamWriter(_stdinPipe.Writer.AsStream(), utf8) { AutoFlush = true };
        _stdinReader = new StreamReader(_stdinPipe.Reader.AsStream(), Encoding.UTF8);
        _stdoutWriter = new StreamWriter(_stdoutPipe.Writer.AsStream(), utf8) { AutoFlush = true };
        StandardOutput = new StreamReader(_stdoutPipe.Reader.AsStream(), Encoding.UTF8);
        _pumpTask = Task.Run(() => PumpTurnsAsync(httpClient, request, bridgeUrl, bridgeToken, logger, _cts.Token));
    }

    public Task WaitForExitAsync(CancellationToken ct) => _pumpTask.WaitAsync(ct);

    public async ValueTask DisposeAsync()
    {
        if (_hasExited) return;
        _hasExited = true;
        await _cts.CancelAsync();
        await _stdinPipe.Writer.CompleteAsync();
        await _stdoutPipe.Writer.CompleteAsync();
        try { await _pumpTask; }
        catch (OperationCanceledException) { }
        StandardInput.Dispose();
        StandardOutput.Dispose();
        _stdinReader.Dispose();
        _stdoutWriter.Dispose();
        _cts.Dispose();
    }

    private async Task PumpTurnsAsync(
        HttpClient httpClient, PiLaunchRequest request, string bridgeUrl, string bridgeToken, ILogger logger, CancellationToken ct)
    {
        try
        {
            while (!ct.IsCancellationRequested && await _stdinReader.ReadLineAsync(ct) is { } line)
            {
                if (!HttpHostClaudeProcessLauncher.TryExtractPrompt(line, out var message)) continue;
                await ExecuteChatTurnAsync(httpClient, request, bridgeUrl, bridgeToken, message, logger, ct);
            }
        }
        catch (OperationCanceledException) { }
        finally
        {
            _hasExited = true;
            await _stdoutPipe.Writer.CompleteAsync();
        }
    }

    private async Task ExecuteChatTurnAsync(
        HttpClient httpClient, PiLaunchRequest request, string bridgeUrl, string bridgeToken,
        string message, ILogger logger, CancellationToken ct)
    {
        try
        {
            using var httpReq = HttpHostClaudeProcessLauncher.BuildChatRequest(request, bridgeUrl, bridgeToken, message);
            using var resp = await httpClient.SendAsync(httpReq, HttpCompletionOption.ResponseHeadersRead, ct);
            if (!resp.IsSuccessStatusCode)
                await EmitHttpErrorAsync(resp, request, logger, ct);
            else
                await StreamResponseNdjsonAsync(resp, ct);
        }
        catch (HttpRequestException ex)
        {
            logger.LogWarning(ex, "Host CLI bridge connection failed project={ProjectId} role={Role} url={BridgeUrl}",
                request.ProjectId, request.Role, bridgeUrl);
            await WriteDeltaAsync($"[Local CLI bridge unreachable at {bridgeUrl}: {ex.Message}]");
        }
        catch (TaskCanceledException ex) when (!ct.IsCancellationRequested)
        {
            logger.LogWarning(ex, "Host CLI bridge timed out project={ProjectId} role={Role} url={BridgeUrl}",
                request.ProjectId, request.Role, bridgeUrl);
            await WriteDeltaAsync($"[Local CLI bridge request timed out at {bridgeUrl}]");
        }
        catch (IOException ex)
        {
            logger.LogWarning(ex, "Host CLI bridge stream interrupted project={ProjectId} role={Role}",
                request.ProjectId, request.Role);
            await WriteDeltaAsync($"[Local CLI bridge stream interrupted: {ex.Message}]");
        }

        await WriteLineAsync("""{"type":"done"}""");
    }

    private async Task EmitHttpErrorAsync(
        HttpResponseMessage resp, PiLaunchRequest request, ILogger logger, CancellationToken ct)
    {
        var body = await resp.Content.ReadAsStringAsync(ct);
        logger.LogWarning("Host CLI bridge returned HTTP {StatusCode} project={ProjectId} role={Role}",
            (int)resp.StatusCode, request.ProjectId, request.Role);
        await WriteDeltaAsync($"[Local CLI bridge HTTP {(int)resp.StatusCode}: {(body.Length > 200 ? body[..200] : body)}]");
    }

    private async Task StreamResponseNdjsonAsync(HttpResponseMessage resp, CancellationToken ct)
    {
        await using var stream = await resp.Content.ReadAsStreamAsync(ct);
        using var reader = new StreamReader(stream, Encoding.UTF8);
        var sawDelta = false;
        while (await reader.ReadLineAsync(ct) is { } line)
        {
            if (string.IsNullOrWhiteSpace(line)) continue;
            var (isDone, emittedDelta) = await ForwardEventLineAsync(line, sawDelta);
            sawDelta |= emittedDelta;
            if (isDone) break;
        }
    }

    private async Task<(bool IsDone, bool EmittedDelta)> ForwardEventLineAsync(string line, bool sawDelta)
    {
        try
        {
            using var doc = JsonDocument.Parse(line);
            return await DispatchEventAsync(doc.RootElement, line, sawDelta);
        }
        catch (JsonException) { return (false, false); }
    }

    private async Task<(bool IsDone, bool EmittedDelta)> DispatchEventAsync(JsonElement root, string raw, bool sawDelta)
    {
        var type = root.TryGetProperty("type", out var t) ? t.GetString() : null;
        return type switch
        {
            "text_delta" => await HandleDeltaEventAsync(root),
            "done" => await HandleDoneEventAsync(root, sawDelta),
            "error" => await HandleErrorEventAsync(root, raw),
            _ => (false, false),
        };
    }

    private async Task<(bool, bool)> HandleDeltaEventAsync(JsonElement root)
    {
        var text = root.TryGetProperty("text", out var txt) ? txt.GetString() : null;
        if (string.IsNullOrEmpty(text)) return (false, false);
        await WriteDeltaAsync(text);
        return (false, true);
    }

    private async Task<(bool, bool)> HandleDoneEventAsync(JsonElement root, bool sawDelta)
    {
        var full = !sawDelta && root.TryGetProperty("text", out var txt) ? txt.GetString() : null;
        if (!string.IsNullOrEmpty(full)) await WriteDeltaAsync(full);
        return (true, true);
    }

    private async Task<(bool, bool)> HandleErrorEventAsync(JsonElement root, string raw)
    {
        var err = root.TryGetProperty("error", out var e) ? e.GetString() : raw;
        await WriteDeltaAsync($"[Local CLI error: {err}]");
        return (false, true);
    }

    private Task WriteDeltaAsync(string text) =>
        WriteLineAsync(JsonSerializer.Serialize(new { type = "text_delta", text }));

    private async Task WriteLineAsync(string jsonLine)
    {
        await _stdoutWriter.WriteLineAsync(jsonLine);
        await _stdoutWriter.FlushAsync();
    }
}
