using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure.Pi;

/// <summary>
/// One long-lived pi process scoped to a (project, role). The process is launched
/// once via StartAsync; every subsequent SendAsync writes a JSONL prompt command
/// and drains stdout until pi finishes the turn, waiting out its own retries. Disposal closes stdin, waits
/// briefly for graceful exit, then kills.
/// </summary>
public sealed class PiSession : IAsyncDisposable
{
    private readonly IPiProcessHandle _handle;
    private readonly ILogger<PiSession> _logger;
    private readonly SemaphoreSlim _gate = new(1, 1);
    private long _lastUsedTicks;
    private bool _disposed;
    private volatile bool _streamEnded;
    private Task<string?>? _pendingRead;
    private readonly TimeSpan _retryDecisionGrace;

    /// <summary>
    /// pi writes auto_retry_start right behind a retryable agent_end, so a silent gap this long
    /// means the error is final. Generous because stdout is a pipe, not a call.
    /// </summary>
    public static readonly TimeSpan DefaultRetryDecisionGrace = TimeSpan.FromSeconds(3);

    public Guid ProjectId { get; }
    public string Role { get; }

    /// <summary>False once the process has gone: the pool must start a new one for the next message.</summary>
    public bool IsUsable => !_streamEnded && !_handle.HasExited;

    public DateTimeOffset LastUsedAt =>
        new DateTimeOffset(Interlocked.Read(ref _lastUsedTicks), TimeSpan.Zero);

    private PiSession(Guid projectId, string role, IPiProcessHandle handle, ILogger<PiSession> logger, TimeSpan retryDecisionGrace)
    {
        ProjectId = projectId;
        Role = role;
        _handle = handle;
        _logger = logger;
        _retryDecisionGrace = retryDecisionGrace;
        _lastUsedTicks = DateTimeOffset.UtcNow.UtcTicks;
    }

    public static async Task<PiSession> StartAsync(
        IPiProcessLauncher launcher, PiLaunchRequest request,
        ILogger<PiSession> logger, CancellationToken ct,
        TimeSpan? retryDecisionGrace = null)
    {
        var handle = await launcher.LaunchAsync(request, ct);
        return new PiSession(request.ProjectId, request.Role, handle, logger, retryDecisionGrace ?? DefaultRetryDecisionGrace);
    }

    /// <summary>Runs one turn and returns the text of its final assistant message.</summary>
    public async Task<string> SendAsync(string message, Func<string, Task>? onToken, CancellationToken ct)
    {
        await _gate.WaitAsync(ct);
        try
        {
            var promptCmd = JsonSerializer.Serialize(new { type = "prompt", message });
            await _handle.StandardInput.WriteLineAsync(promptCmd);
            await _handle.StandardInput.FlushAsync();

            var reply = await DrainUntilDoneAsync(onToken, ct);
            Interlocked.Exchange(ref _lastUsedTicks, DateTimeOffset.UtcNow.UtcTicks);
            return reply;
        }
        finally
        {
            _gate.Release();
        }
    }

    private async Task<string> DrainUntilDoneAsync(Func<string, Task>? onToken, CancellationToken ct)
    {
        string? unresolvedError = null;
        var reply = new System.Text.StringBuilder();
        while (!ct.IsCancellationRequested)
        {
            var read = await ReadNextLineAsync(waitBounded: unresolvedError is not null, ct);
            if (read.TimedOut) throw TurnFailed(unresolvedError!, "no retry followed the failed attempt");
            if (read.Line is null) throw ProcessEndedEarly();

            // Skip non-JSON lines (e.g. [mcp-cache] startup output from entrypoint.sh
            // which arrives on the same stdout pipe before pi begins its JSON-RPC stream).
            if (PiEvent.Parse(read.Line) is not { } evt) continue;

            var step = Advance(evt, unresolvedError);
            if (step.Done) return reply.ToString();
            unresolvedError = step.UnresolvedError;
            await CollectTokenAsync(evt, reply, onToken);
        }
        throw new OperationCanceledException(ct);
    }

    private static async Task CollectTokenAsync(PiEvent evt, System.Text.StringBuilder reply, Func<string, Task>? onToken)
    {
        if (evt.StartsAssistantMessage) reply.Clear();
        if (evt.Token is not { } token) return;
        reply.Append(token);
        if (onToken is not null) await onToken(token);
    }

    // pi emits agent_end for every attempt, including ones it is about to retry, so an errored
    // agent_end only settles the turn once pi says no retry is coming.
    private TurnStep Advance(PiEvent evt, string? unresolvedError) => evt.Type switch
    {
        "done" => TurnStep.Finished,
        "agent_end" => evt.FailedWith is { } error ? TurnStep.Awaiting(error) : TurnStep.Finished,
        "agent_start" => TurnStep.Awaiting(null),
        "auto_retry_start" => RetryStarted(evt),
        "auto_retry_end" when evt.RetrySucceeded == false => throw TurnFailed(evt.FinalError ?? unresolvedError ?? "unknown error", "pi gave up retrying"),
        "auto_retry_end" => TurnStep.Awaiting(null),
        _ => TurnStep.Awaiting(unresolvedError),
    };

    private TurnStep RetryStarted(PiEvent evt)
    {
        _logger.LogWarning(
            "Agent retrying after provider error project={ProjectId} role={Role} attempt={Attempt}/{MaxAttempts} error={Error}",
            ProjectId, Role, evt.Attempt, evt.MaxAttempts, evt.ErrorMessage);
        return TurnStep.Awaiting(null);
    }

    private PiTurnFailedException TurnFailed(string providerError, string reason)
    {
        _logger.LogError(
            "Agent turn failed project={ProjectId} role={Role} reason={Reason} error={Error}",
            ProjectId, Role, reason, providerError);
        return new PiTurnFailedException(providerError);
    }

    // One pending read survives a timeout: abandoning it would drop the line it later receives,
    // and that line belongs to this or the next turn.
    private async Task<(bool TimedOut, string? Line)> ReadNextLineAsync(bool waitBounded, CancellationToken ct)
    {
        var read = _pendingRead ??= Task.Run(() => _handle.StandardOutput.ReadLine());
        try
        {
            if (waitBounded && await Task.WhenAny(read, Task.Delay(_retryDecisionGrace, ct)) != read)
                return (true, null);
            return (false, await read.WaitAsync(ct));
        }
        finally
        {
            if (read.IsCompleted) _pendingRead = null;
        }
    }

    private readonly record struct TurnStep(bool Done, string? UnresolvedError)
    {
        public static TurnStep Finished => new(true, null);
        public static TurnStep Awaiting(string? unresolvedError) => new(false, unresolvedError);
    }

    // End of output without a done event means the process died mid-turn. Returning normally would
    // save an empty reply, which looks like an agent with nothing to say.
    private InvalidOperationException ProcessEndedEarly()
    {
        _streamEnded = true;
        var errors = _handle.RecentErrorOutput;
        _logger.LogError("Agent process ended mid-turn project={ProjectId} role={Role} stderr={Errors}", ProjectId, Role, errors);
        return new InvalidOperationException(
            $"the {Role} agent process ended before it answered. Last output: {(errors.Length > 0 ? errors : "(none)")}");
    }

    public async ValueTask DisposeAsync()
    {
        if (_disposed) return;
        _disposed = true;
        await _handle.DisposeAsync();
        _gate.Dispose();
    }
}
