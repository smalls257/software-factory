using System.Diagnostics;
using System.Net;
using System.Text.Json;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure;

/// <summary>
/// Blocks orchestrator startup until context-service reports its migration ledger
/// is applied. Makes boot ordering explicit so the orchestrator can stop DDL-ing
/// context-service-owned tables: it never runs against an unmigrated peer, and a
/// timeout fails loud rather than proceeding silently.
///
/// Termination is governed by wall clock (a <c>budget</c> checked via <see cref="Stopwatch"/>),
/// not by attempt count: an attempt-counted budget lets total
/// boot-block duration vary by up to ~3.5x depending on which failure mode dominates
/// (fast connection-refused vs. a peer that accepts the connection but hangs on every
/// request, paying the full per-attempt HttpClient timeout each time). <c>maxAttempts</c>
/// remains a secondary bound -- useful if the caller wants a tight loop stopped even
/// though wall clock hasn't run out -- but the budget is what guarantees a constant,
/// operator-reasonable worst case regardless of which failure mode is in play.
/// </summary>
public sealed class UpstreamMigrationsGate(HttpClient client, ILogger<UpstreamMigrationsGate> logger)
{
    // Every attempt would be 150 lines of noise on the dominant fast-refusal path;
    // no signal for the full window would reproduce the Black Box this exists to close.
    // 30s keeps an operator watching boot logs oriented without drowning the log.
    private static readonly TimeSpan ProgressLogInterval = TimeSpan.FromSeconds(30);

    public async Task WaitUntilAppliedAsync(
        int maxAttempts, TimeSpan delay, TimeSpan budget, CancellationToken ct = default)
    {
        var (applied, attempts, elapsed, lastObserved) =
            await ProbeUntilAppliedOrBudgetExhaustedAsync(maxAttempts, delay, budget, ct);
        if (applied)
        {
            logger.LogInformation(
                "context-service migrations applied after {Attempt} attempt(s), {Elapsed}.", attempts, elapsed);
            return;
        }
        // Carrying what the gate last actually saw distinguishes "still pending" from a peer
        // that's permanently misconfigured (e.g. 503 auth-not-configured) -- both retry
        // identically, but they are not the same problem to fix. Elapsed/budget are surfaced
        // alongside the attempt count so the wall-clock guarantee this class makes is visible
        // in the one place an operator reads under incident pressure, not just in the XML doc.
        throw new TimeoutException(
            $"context-service migrations not 'applied' after {attempts} attempts over {elapsed} " +
            $"(budget {budget}) (last observed: {lastObserved}). Refusing to boot against an unmigrated peer.");
    }

    private async Task<(bool Applied, int Attempts, TimeSpan Elapsed, string LastObserved)>
        ProbeUntilAppliedOrBudgetExhaustedAsync(int maxAttempts, TimeSpan delay, TimeSpan budget, CancellationToken ct)
    {
        var overallElapsed = Stopwatch.StartNew();
        var sinceLastLog = Stopwatch.StartNew();
        var lastObserved = "no response received";
        var attempt = 0;
        while (attempt < maxAttempts && overallElapsed.Elapsed < budget)
        {
            attempt++;
            (var applied, lastObserved) = await ProbeAsync(ct);
            if (applied)
                return (true, attempt, overallElapsed.Elapsed, lastObserved);
            LogProgressIfDue(attempt, maxAttempts, overallElapsed.Elapsed, lastObserved, sinceLastLog);
            await DelayIfBudgetRemainsAsync(attempt, maxAttempts, delay, overallElapsed, budget, ct);
        }
        return (false, attempt, overallElapsed.Elapsed, lastObserved);
    }

    // Skips the delay once neither bound has room left, so a budget expiring mid-attempt
    // doesn't pay one extra `delay` before the loop condition gets a chance to exit.
    private static async Task DelayIfBudgetRemainsAsync(
        int attempt, int maxAttempts, TimeSpan delay, Stopwatch overallElapsed, TimeSpan budget, CancellationToken ct)
    {
        if (attempt < maxAttempts && overallElapsed.Elapsed < budget)
            await Task.Delay(delay, ct);
    }

    // First attempt always logs (the "silence, then death" window starts here); after
    // that, cadence is wall-clock rather than attempt-count so it stays meaningful
    // regardless of the caller's delay value.
    private void LogProgressIfDue(
        int attempt, int maxAttempts, TimeSpan elapsed, string lastObserved, Stopwatch sinceLastLog)
    {
        if (attempt != 1 && sinceLastLog.Elapsed < ProgressLogInterval)
            return;
        logger.LogInformation(
            "Still waiting for context-service migrations: attempt {Attempt}/{MaxAttempts}, " +
            "elapsed {Elapsed}, last observed: {LastObserved}.",
            attempt, maxAttempts, elapsed, lastObserved);
        sinceLastLog.Restart();
    }

    private async Task<(bool Applied, string Observed)> ProbeAsync(CancellationToken ct)
    {
        try
        {
            using var resp = await client.GetAsync("/health/migrations", ct);
            if (RefusedByPeer(resp))
                throw new InvalidOperationException(RefusalMessage(resp));
            return await ClassifyAsync(resp, ct);
        }
        catch (HttpRequestException ex)
        {
            return (false, $"connection failed ({ex.Message})"); // peer not listening/resolvable yet — retry
        }
        catch (TaskCanceledException) when (!ct.IsCancellationRequested)
        {
            // HttpClient.Timeout fired (peer accepted the TCP connection but never
            // answered — e.g. still initializing its DB pool). Not caller cancellation,
            // which would set ct.IsCancellationRequested and should propagate instead.
            return (false, "request timed out");
        }
        catch (JsonException)
        {
            return (false, "non-JSON response body"); // peer answered but body isn't ready — retry
        }
    }

    // 401/403 mean this caller is not authenticated to ask. Retrying reports
    // "peer unmigrated" at timeout, which names the wrong system.
    private static bool RefusedByPeer(HttpResponseMessage resp) =>
        resp.StatusCode is HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden;

    private static string RefusalMessage(HttpResponseMessage resp) =>
        $"context-service refused the migrations probe ({(int)resp.StatusCode}). " +
        "The orchestrator's context-service client is missing or carrying a stale API key.";

    private static async Task<(bool Applied, string Observed)> ClassifyAsync(
        HttpResponseMessage resp, CancellationToken ct)
    {
        var body = await resp.Content.ReadAsStringAsync(ct);
        if (!resp.IsSuccessStatusCode)
            return (false, $"{(int)resp.StatusCode} {DetailOrRaw(body)}");
        using var doc = JsonDocument.Parse(body);
        // TryGetProperty throws InvalidOperationException when the root isn't a
        // JSON object (e.g. a bare array/scalar from a proxy or path rewrite) —
        // guard the document SHAPE before reading properties out of it, the same
        // way AsPlainString guards individual VALUE kinds below.
        if (doc.RootElement.ValueKind != JsonValueKind.Object)
            return (false, $"200 non-object body {body}");
        var status = doc.RootElement.TryGetProperty("status", out var s) ? AsPlainString(s) : "<missing>";
        return (status == "applied", $"200 status={status}");
    }

    private static string DetailOrRaw(string body)
    {
        try
        {
            using var doc = JsonDocument.Parse(body);
            if (doc.RootElement.ValueKind != JsonValueKind.Object)
                return body; // non-object error body — surface the raw text as-is
            return doc.RootElement.TryGetProperty("detail", out var d) ? AsPlainString(d) : body;
        }
        catch (JsonException)
        {
            return body; // not JSON at all — surface the raw text as-is
        }
    }

    // JsonElement.GetString() throws InvalidOperationException on a non-string
    // value (e.g. a proxy/gateway error page shaped like {"status":502}). That
    // exception type collides with the one RefusalMessage throws for 401/403,
    // so an unguarded GetString() here would surface as "context-service
    // refused the probe" — the exact wrong-system misdiagnosis this task exists
    // to close, re-entered through a parsing bug instead of a transport one.
    private static string AsPlainString(JsonElement element) =>
        element.ValueKind == JsonValueKind.String
            ? element.GetString()!
            : element.GetRawText();
}
