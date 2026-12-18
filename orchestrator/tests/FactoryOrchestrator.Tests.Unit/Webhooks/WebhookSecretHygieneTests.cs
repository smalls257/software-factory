using System.Security.Cryptography;
using System.Text;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Configuration;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Webhooks;

/// A publicly known placeholder must never authenticate a delivery, and a captured signed delivery
/// must not run its handler twice.
public class WebhookSecretHygieneTests
{
    private const string Body = "{}";

    private static IConfiguration Config(params (string Key, string Value)[] values) =>
        new ConfigurationBuilder().AddInMemoryCollection(values.ToDictionary(v => v.Key, v => (string?)v.Value)).Build();

    private static string Sign(string secret) =>
        "sha256=" + Convert.ToHexString(HMACSHA256.HashData(Encoding.UTF8.GetBytes(secret), Encoding.UTF8.GetBytes(Body))).ToLowerInvariant();

    private static HttpContext Ctx(string? signature = null, string? factoryToken = null)
    {
        var ctx = new DefaultHttpContext();
        ctx.Request.Body = new MemoryStream(Encoding.UTF8.GetBytes(Body));
        ctx.Request.Headers["X-GitHub-Event"] = "ping";
        if (signature is not null) ctx.Request.Headers["X-Hub-Signature-256"] = signature;
        if (factoryToken is not null) ctx.Request.Headers["X-Factory-Token"] = factoryToken;
        return ctx;
    }

    private static WebhooksController Hooks(IConfiguration config, HttpContext ctx) =>
        new(Substitute.For<IGitHubPrService>(), Substitute.For<Mediator.IMediator>(), config,
            Substitute.For<IWebhookEventRepository>(), Substitute.For<IWebhookReplayLedger>(), null!, NullLogger<WebhooksController>.Instance)
        { ControllerContext = new ControllerContext { HttpContext = ctx } };

    [Theory]
    [InlineData("set-me")]
    [InlineData("changeme")]
    [InlineData("  ")]
    public async Task GitHub_SignedWithAPlaceholderSecret_IsRefusedAsNotConfigured(string placeholder)
    {
        var result = await Hooks(Config(("GitHub:WebhookSecret", placeholder)), Ctx(signature: Sign(placeholder)))
            .GitHubWebhook(CancellationToken.None);
        Assert.Equal(503, Assert.IsAssignableFrom<ObjectResult>(result).StatusCode);
    }

    [Fact]
    public async Task Alert_PresentingTheShippedPlaceholderAsItsToken_IsRefusedAsNotConfigured()
    {
        var ctx = Ctx();
        ctx.Request.Headers["X-Factory-Webhook-Token"] = "set-me";
        var alerts = new AlertWebhooksController(null!, Config(("Factory:WebhookSecret", "set-me")), NullLogger<AlertWebhooksController>.Instance)
        { ControllerContext = new ControllerContext { HttpContext = ctx } };
        var result = await alerts.ReceiveAlert(CancellationToken.None);
        Assert.Equal(503, Assert.IsAssignableFrom<ObjectResult>(result).StatusCode);
    }

    [Fact]
    public async Task GitHub_StaticFactoryTokenAloneNoLongerAuthenticates()
    {
        var config = Config(("GitHub:WebhookSecret", "real-secret"), ("FACTORY_GITHUB_ACTIONS_TOKEN", "tok"));
        var result = await Hooks(config, Ctx(factoryToken: "tok")).GitHubWebhook(CancellationToken.None);
        Assert.IsType<UnauthorizedObjectResult>(result);
    }

    [Fact]
    public async Task ReplayOfAnAlreadyHandledDelivery_DoesNotRunTheHandlerAgain()
    {
        var handlerRuns = 0;
        var result = await Dispatch(new Ledger("d-1"), "d-1", () => { handlerRuns++; return Task.FromResult<IActionResult>(new OkResult()); });
        Assert.IsType<OkResult>(result);
        Assert.Equal(0, handlerRuns);
    }

    [Fact]
    public async Task RetryOfADeliveryThatFailedBefore_StillRunsTheHandler()
    {
        var handlerRuns = 0;
        await Dispatch(new Ledger(), "d-2", () => { handlerRuns++; return Task.FromResult<IActionResult>(new OkResult()); });
        Assert.Equal(1, handlerRuns);
    }

    // The signature covers the body only, so a replayer controls X-GitHub-Delivery; the dedupe key
    // must be derived from what the signature protects.
    [Fact]
    public void ReplayKey_DependsOnTheSignedBodyAlone()
    {
        Assert.Equal(WebhookAuthAndAudit.ReplayKey("{\"a\":1}"), WebhookAuthAndAudit.ReplayKey("{\"a\":1}"));
        Assert.NotEqual(WebhookAuthAndAudit.ReplayKey("{\"a\":1}"), WebhookAuthAndAudit.ReplayKey("{\"a\":2}"));
    }

    [Fact]
    public async Task ResendOfACapturedBodyUnderAnyDeliveryHeader_DoesNotRunTheHandlerAgain()
    {
        var handlerRuns = 0;
        var key = WebhookAuthAndAudit.ReplayKey("{\"pull_request\":{\"number\":7}}");
        var result = await Dispatch(new Ledger(key), key, () => { handlerRuns++; return Task.FromResult<IActionResult>(new OkResult()); });
        Assert.IsType<OkResult>(result);
        Assert.Equal(0, handlerRuns);
    }

    [Fact]
    public async Task UnreadableReplayStore_RefusesTheDeliveryInsteadOfRunningIt()
    {
        var handlerRuns = 0;
        var result = await Dispatch(new Ledger(broken: true), "d-3", () => { handlerRuns++; return Task.FromResult<IActionResult>(new OkResult()); });
        Assert.Equal(503, Assert.IsAssignableFrom<ObjectResult>(result).StatusCode);
        Assert.Equal(0, handlerRuns);
    }

    [Fact]
    public async Task ASuccessfulDelivery_StaysClaimedInTheLedgerNotJustTheLog()
    {
        var ledger = new Ledger();
        await Dispatch(ledger, "body-sha256:abc", () => Task.FromResult<IActionResult>(new OkResult()));
        Assert.Contains("body-sha256:abc", ledger.Held);
    }

    [Fact]
    public async Task AFailedDelivery_ReleasesItsClaim_SoARedeliveryStillRuns()
    {
        var ledger = new Ledger();
        await Dispatch(ledger, "body-sha256:def", () => Task.FromResult<IActionResult>(new StatusCodeResult(500)));
        Assert.Empty(ledger.Held);
    }

    [Fact]
    public async Task ConcurrentReplaysOfOneBody_RunTheHandlerOnce()
    {
        var gate = new TaskCompletionSource();
        var handlerRuns = 0;
        Task<IActionResult> Slow() { Interlocked.Increment(ref handlerRuns); return gate.Task.ContinueWith<IActionResult>(_ => new OkResult()); }
        var ledger = new Ledger();
        var first = Dispatch(ledger, "body-sha256:race", Slow);
        var second = Dispatch(ledger, "body-sha256:race", Slow);
        await Task.Delay(100);
        gate.SetResult();
        await Task.WhenAll(first, second);
        Assert.Equal(1, handlerRuns);
    }

    private static async Task<IActionResult> Dispatch(IWebhookReplayLedger ledger, string delivery, Func<Task<IActionResult>> handler, string eventType = "workflow_run")
    {
        using var payload = System.Text.Json.JsonDocument.Parse("{}");
        return await WebhookAuthAndAudit.AuditedDispatchAsync(
            new SilentLog(), ledger, NullLogger.Instance, delivery, eventType, payload, handler, CancellationToken.None);
    }

    /// Stub ledger with an atomic claim: only the named key starts out claimed; it can also refuse to answer.
    private sealed class Ledger(string? seen = null, bool broken = false) : IWebhookReplayLedger
    {
        private readonly HashSet<string> _held = seen is null ? [] : [seen];
        public Task MarkHandledAsync(string replayKey, CancellationToken ct) => Task.CompletedTask;
        public IReadOnlyCollection<string> Held { get { lock (_held) return [.. _held]; } }
        public Task<bool> TryClaimAsync(string replayKey, CancellationToken ct)
        {
            if (broken) throw new InvalidOperationException("db down");
            lock (_held) return Task.FromResult(_held.Add(replayKey));
        }
        public Task ReleaseAsync(string replayKey, CancellationToken ct) { lock (_held) _held.Remove(replayKey); return Task.CompletedTask; }
    }

    private sealed class SilentLog : IWebhookEventRepository
    {
        public Task<Guid> RecordAsync(string deliveryId, string eventType, string? action, string? repo, int? prNumber,
            System.Text.Json.JsonDocument payload, CancellationToken ct) => Task.FromResult(Guid.NewGuid());
        public Task UpdateResultAsync(Guid id, bool handled, string result, CancellationToken ct) => Task.CompletedTask;
        public Task<IReadOnlyList<FactoryOrchestrator.Core.Models.WebhookEvent>> ListByPrAsync(string repo, int prNumber, CancellationToken ct) =>
            Task.FromResult<IReadOnlyList<FactoryOrchestrator.Core.Models.WebhookEvent>>([]);
    }

    [Fact]
    public void StartupRefusesAPlaceholderWebhookSecretAndNamesTheSetting()
    {
        var problem = Assert.Single(WebhookSecretPolicy.PlaceholderSettings(Config(("Jira:WebhookSecret", "set-me"))));
        Assert.Contains("JIRA_WEBHOOK_SECRET", problem);
    }

    [Fact]
    public void StartupAcceptsBlankAndRealSecrets()
    {
        var config = Config(("GitHub:WebhookSecret", ""), ("Factory:WebhookSecret", "k3y-xyz"));
        Assert.Empty(WebhookSecretPolicy.PlaceholderSettings(config));
    }
}
