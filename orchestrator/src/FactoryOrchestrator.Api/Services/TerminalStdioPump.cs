using System.Diagnostics;
using System.Net.WebSockets;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// Bidirectional WebSocket-to-Process stdio pump for interactive container PTY sessions.
/// Extracted from TerminalController so transport framing stays separate from HTTP/session setup.
/// </summary>
internal static class TerminalStdioPump
{
    public static async Task PumpUntilExitAsync(
        Process process,
        WebSocket ws,
        string? containerName,
        Guid projectId,
        string role,
        Guid conversationId,
        CancellationTokenSource linkedCts,
        ILogger logger)
    {
        var stdoutTask = PipeStdoutToWsAsync(process, ws, logger, linkedCts.Token);
        var stdinTask = PipeWsToStdinAsync(ws, process, logger, linkedCts.Token);
        _ = DrainStderrAsync(process, logger, linkedCts.Token);

        await Task.WhenAny(stdoutTask, stdinTask);
        await linkedCts.CancelAsync();

        if (!process.HasExited)
            process.Kill(entireProcessTree: true);

        try { await Task.WhenAll(stdoutTask, stdinTask); } catch { }
        logger.LogDebug("Stdio pump finished: project={ProjectId} role={Role} conv={ConvId} container={Container}",
            projectId, role, conversationId, containerName ?? "none");
    }

    private static async Task PipeStdoutToWsAsync(Process process, WebSocket ws, ILogger logger, CancellationToken ct)
    {
        var buf = new byte[4096];
        long totalBytes = 0;
        try
        {
            while (!ct.IsCancellationRequested && ws.State == WebSocketState.Open)
            {
                var read = await process.StandardOutput.BaseStream.ReadAsync(buf, ct);
                if (read == 0) { logger.LogInformation("stdout->ws: EOF after {Bytes} bytes", totalBytes); break; }
                totalBytes += read;
                await ws.SendAsync(buf.AsMemory(0, read), WebSocketMessageType.Binary, endOfMessage: true, ct);
            }
        }
        catch (OperationCanceledException) { logger.LogInformation("stdout->ws: cancelled after {Bytes} bytes", totalBytes); }
        catch (Exception ex) when (ex is not OutOfMemoryException)
        {
            logger.LogWarning(ex, "stdout->ws: error after {Bytes} bytes, ws.State={State}", totalBytes, ws.State);
        }
    }

    private static async Task PipeWsToStdinAsync(WebSocket ws, Process process, ILogger logger, CancellationToken ct)
    {
        var buf = new byte[4096];
        long totalBytes = 0;
        try
        {
            while (!ct.IsCancellationRequested && ws.State == WebSocketState.Open)
            {
                var result = await ws.ReceiveAsync(buf, ct);
                if (result.MessageType == WebSocketMessageType.Close)
                {
                    logger.LogInformation("ws->stdin: client sent close after {Bytes} bytes", totalBytes);
                    break;
                }
                totalBytes += result.Count;
                await process.StandardInput.BaseStream.WriteAsync(buf.AsMemory(0, result.Count), ct);
                await process.StandardInput.BaseStream.FlushAsync(ct);
            }
        }
        catch (OperationCanceledException) { logger.LogInformation("ws->stdin: cancelled after {Bytes} bytes", totalBytes); }
        catch (Exception ex) when (ex is not OutOfMemoryException)
        {
            logger.LogWarning(ex, "ws->stdin: error after {Bytes} bytes, ws.State={State}", totalBytes, ws.State);
        }
    }

    private static async Task DrainStderrAsync(Process process, ILogger logger, CancellationToken ct)
    {
        try
        {
            while (true)
            {
                var line = await process.StandardError.ReadLineAsync(ct);
                if (line is null) break;
                logger.LogWarning("[PI-STDERR] {Line}", line);
            }
        }
        catch { }
    }
}
