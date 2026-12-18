using System.Net;
using System.Net.Http;
using System.Threading;
using System.Threading.Tasks;
using FactoryOrchestrator.Infrastructure;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;

namespace FactoryOrchestrator.Tests.Unit;

public class UpstreamMigrationsGateTests
{
    private sealed class StubHandler(Queue<HttpResponseMessage> responses) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
            => Task.FromResult(responses.Dequeue());
    }

    private static HttpResponseMessage Json(string body, HttpStatusCode code = HttpStatusCode.OK)
        => new(code) { Content = new StringContent(body) };

    // Every existing test below asserts something other than the wall-clock bound
    // itself (retry classification, message content) and uses a tiny maxAttempts/delay
    // that finishes in milliseconds, so a generous fixed budget never fires for them.
    // The budget-is-the-terminating-bound guarantee (F12) is asserted directly by the
    // two tests at the bottom of this file instead.
    private static readonly TimeSpan TestBudget = TimeSpan.FromMinutes(5);

    // Captures log entries the same way AgentContainerStalenessSweeperTests does, so
    // the periodic-progress fix (F13) can be asserted on directly instead of trusting
    // that a log call was written somewhere in the method body.
    private sealed class CapturingLogger<T> : ILogger<T>
    {
        public readonly List<(LogLevel Level, string Message)> Entries = [];

        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => true;

        public void Log<TState>(
            LogLevel logLevel, EventId eventId, TState state, Exception? exception,
            Func<TState, Exception?, string> formatter) =>
            Entries.Add((logLevel, formatter(state, exception)));
    }

    [Fact]
    public async Task ReturnsWhenUpstreamReportsApplied()
    {
        var responses = new Queue<HttpResponseMessage>();
        responses.Enqueue(Json("{\"status\":\"pending\"}"));
        responses.Enqueue(Json("{\"status\":\"applied\",\"migrations_applied\":34}"));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        await gate.WaitUntilAppliedAsync(maxAttempts: 5, delay: TimeSpan.Zero, budget: TestBudget);
    }

    [Fact]
    public async Task ThrowsLoudlyWhenNeverApplied()
    {
        var responses = new Queue<HttpResponseMessage>();
        for (int i = 0; i < 3; i++) responses.Enqueue(Json("{\"status\":\"pending\"}"));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 3, delay: TimeSpan.Zero, budget: TestBudget));
    }

    [Fact]
    public async Task Unauthorized_FailsImmediately_NamingAuthentication()
    {
        // 401 means the caller is unauthenticated, not that the peer is unmigrated.
        // Retrying for two minutes and then reporting "not applied" sends the
        // operator to the wrong system.
        // 5 responses queued but maxAttempts=5: if the fail-fast branch regressed
        // and the loop retried instead, it would drain the queue and throw
        // InvalidOperationException from Queue.Dequeue on an empty queue — the
        // same exception TYPE this test asserts. The message assertion below is
        // what actually discriminates "failed fast" from "retried to exhaustion".
        var responses = new Queue<HttpResponseMessage>();
        for (int i = 0; i < 5; i++) responses.Enqueue(Json(string.Empty, HttpStatusCode.Unauthorized));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 5, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));

        Assert.Contains("401", ex.Message);
    }

    [Fact]
    public async Task Forbidden_FailsImmediately_NamingAuthentication()
    {
        // 403 means the key was presented but rejected — same wrong-system
        // misdiagnosis as 401 if left to retry to timeout.
        var responses = new Queue<HttpResponseMessage>();
        for (int i = 0; i < 5; i++) responses.Enqueue(Json(string.Empty, HttpStatusCode.Forbidden));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 5, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));

        Assert.Contains("403", ex.Message);
    }

    [Fact]
    public async Task NotFound_Retries_ThenTimesOut()
    {
        // The endpoint may not be registered yet while context-service is still
        // starting up — treat like "not applied", not like a refusal.
        var responses = new Queue<HttpResponseMessage>();
        responses.Enqueue(Json(string.Empty, HttpStatusCode.NotFound));
        responses.Enqueue(Json(string.Empty, HttpStatusCode.NotFound));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 2, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));
    }

    [Fact]
    public async Task ServerError_Retries_ThenTimesOut()
    {
        // A 500 mid-startup (e.g. DB pool not ready) is transient, not a verdict.
        var responses = new Queue<HttpResponseMessage>();
        responses.Enqueue(Json(string.Empty, HttpStatusCode.InternalServerError));
        responses.Enqueue(Json(string.Empty, HttpStatusCode.InternalServerError));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 2, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));
    }

    [Fact]
    public async Task NonJsonBody_Retries_ThenTimesOut()
    {
        // A reverse proxy or half-started peer can return an HTML error page
        // before the app is actually serving JSON.
        var responses = new Queue<HttpResponseMessage>();
        responses.Enqueue(Json("<html>not ready</html>"));
        responses.Enqueue(Json("<html>not ready</html>"));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 2, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));
    }

    [Fact]
    public async Task ConnectionRefused_Retries_ThenTimesOut()
    {
        // The peer container may not be listening yet at all during compose boot.
        var client = new HttpClient(new ThrowingHandler(new HttpRequestException("refused")))
        { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 2, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));
    }

    [Fact]
    public async Task RequestTimesOut_Retries_ThenTimesOut()
    {
        // HttpClient.Timeout throws TaskCanceledException, not HttpRequestException.
        // A peer that accepts the TCP connection but doesn't answer (DB pool still
        // initializing) is an ordinary early-boot state, not a refusal — it must
        // retry, not escape the loop and abort boot.
        var client = new HttpClient(new ThrowingHandler(new TaskCanceledException("timed out")))
        { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 2, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));
    }

    [Fact]
    public async Task PermanentMisconfiguration_TimeoutMessage_NamesLastObservedDetail()
    {
        // 503 "auth not configured" (context-service missing its own API key env
        // var) is a permanent misconfiguration, not a startup race — but it must
        // still retry (it's also what a peer mid-warmup could plausibly return).
        // The fix is that the operator is told what was actually seen, not a
        // generic "not applied" message identical to ordinary pending-migration.
        var responses = new Queue<HttpResponseMessage>();
        for (int i = 0; i < 2; i++)
            responses.Enqueue(Json("{\"detail\":\"auth not configured\"}", HttpStatusCode.ServiceUnavailable));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        var ex = await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 2, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));

        Assert.Contains("503", ex.Message);
        Assert.Contains("auth not configured", ex.Message);
    }

    [Fact]
    public async Task NonStringStatusField_Retries_ThenTimesOut_WithoutMisnamingAsRefusal()
    {
        // JsonElement.GetString() throws InvalidOperationException on a non-string
        // value (e.g. a gateway/proxy error page shaped like {"status":502}). That
        // exception type collides with the one thrown for 401/403 refusal, so an
        // unguarded read would misreport this as "context-service refused the
        // probe" — the original bug, re-entered through a parsing path instead of
        // a transport one.
        var responses = new Queue<HttpResponseMessage>();
        for (int i = 0; i < 2; i++) responses.Enqueue(Json("{\"status\":502}"));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        var ex = await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 2, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));

        Assert.Contains("502", ex.Message);
        Assert.DoesNotContain("refused", ex.Message);
    }

    [Fact]
    public async Task JsonArrayBody_Retries_ThenTimesOut_WithoutMisnamingAsRefusal()
    {
        // TryGetProperty throws InvalidOperationException when the root element
        // isn't a JSON object — a bare array parses cleanly (no JsonException)
        // but then blows up reading "status" off it. Same exception-type collision
        // with the 401/403 refusal path as the non-string-value bug.
        var responses = new Queue<HttpResponseMessage>();
        for (int i = 0; i < 2; i++) responses.Enqueue(Json("[{\"unexpected\":\"shape\"}]"));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        var ex = await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 2, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));

        Assert.DoesNotContain("refused", ex.Message);
    }

    [Fact]
    public async Task BareScalarBody_Retries_ThenTimesOut_WithoutMisnamingAsRefusal()
    {
        // A bare JSON scalar ("ok", 123, true) also parses cleanly and also has
        // no properties to read — same root-shape guard covers it.
        var responses = new Queue<HttpResponseMessage>();
        for (int i = 0; i < 2; i++) responses.Enqueue(Json("\"ok\""));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);

        var ex = await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 2, delay: TimeSpan.FromMilliseconds(1), budget: TestBudget));

        Assert.DoesNotContain("refused", ex.Message);
    }

    [Fact]
    public async Task EmitsPeriodicProgress_CarryingAttemptElapsedAndLastObserved()
    {
        // F13: a hung-peer boot must not be silent for the full retry budget. The gate
        // logs periodically (not every attempt — that's noise) and the operator's only
        // signal during a live incident is whatever that line carries, so assert on the
        // actual content rather than just "something got logged".
        var responses = new Queue<HttpResponseMessage>();
        for (int i = 0; i < 3; i++) responses.Enqueue(Json("{\"status\":\"pending\"}"));
        var client = new HttpClient(new StubHandler(responses)) { BaseAddress = new Uri("http://ctx") };
        var logger = new CapturingLogger<UpstreamMigrationsGate>();
        var gate = new UpstreamMigrationsGate(client, logger);

        await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 3, delay: TimeSpan.Zero, budget: TestBudget));

        var progressLine = Assert.Single(logger.Entries, e => e.Message.Contains("attempt 1"));
        Assert.True(progressLine.Level >= LogLevel.Information, "progress must survive default production LogLevel");
        Assert.Contains("status=pending", progressLine.Message);
    }

    [Fact]
    public async Task ConnectionRefusedLoop_TerminatesWithinBudget_NotAfterExhaustingMaxAttempts()
    {
        // F12: before this fix, total boot-block duration was attempt-counted, so a
        // fast connection-refused loop (~2s/attempt in production) could still run for
        // the full maxAttempts x delay product. A tiny budget here stands in for that
        // production asymmetry: maxAttempts x delay is far larger than the budget, so
        // only the wall-clock bound can be what stops the loop.
        var client = new HttpClient(new ThrowingHandler(new HttpRequestException("refused")))
        { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);
        var budget = TimeSpan.FromMilliseconds(200);
        var stopwatch = System.Diagnostics.Stopwatch.StartNew();

        await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 100_000, delay: TimeSpan.FromMilliseconds(20), budget: budget));

        Assert.True(stopwatch.Elapsed < budget + TimeSpan.FromSeconds(2),
            $"expected termination near the {budget} budget, took {stopwatch.Elapsed}");
    }

    [Fact]
    public async Task HangingProbeLoop_TerminatesWithinSameBudget_AsConnectionRefusedLoop()
    {
        // F12's entire point: a peer that accepts the connection but eats the probe
        // timeout every round must terminate within the SAME wall-clock budget as the
        // fast-refusal path above, not the ~3.5x-worse attempt-counted budget the old
        // implementation gave it. SlowHandler stands in for that per-attempt cost.
        var client = new HttpClient(new SlowHandler(TimeSpan.FromMilliseconds(60)))
        { BaseAddress = new Uri("http://ctx") };
        var gate = new UpstreamMigrationsGate(client, NullLogger<UpstreamMigrationsGate>.Instance);
        var budget = TimeSpan.FromMilliseconds(200);
        var stopwatch = System.Diagnostics.Stopwatch.StartNew();

        await Assert.ThrowsAsync<TimeoutException>(() =>
            gate.WaitUntilAppliedAsync(maxAttempts: 100_000, delay: TimeSpan.FromMilliseconds(20), budget: budget));

        Assert.True(stopwatch.Elapsed < budget + TimeSpan.FromSeconds(2),
            $"expected termination near the {budget} budget, took {stopwatch.Elapsed}");
    }

    private sealed class ThrowingHandler(Exception ex) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
            => throw ex;
    }

    // Stands in for a peer that accepts the TCP connection but hangs before answering --
    // each probe genuinely costs perAttemptCost of wall-clock time, the same way a real
    // HttpClient.Timeout would, so the budget check has to observe elapsed time correctly
    // rather than assuming every attempt is cheap.
    private sealed class SlowHandler(TimeSpan perAttemptCost) : HttpMessageHandler
    {
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            await Task.Delay(perAttemptCost, ct);
            return Json("{\"status\":\"pending\"}");
        }
    }
}
