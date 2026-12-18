using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Webhooks;

/// A claim without a "handled" report is only a lease; if the handler's outcome is never recorded,
/// a process crash would turn the sender's redelivery into a silent drop.
public class WebhookClaimLeaseTests
{
    private static async Task<IWebhookReplayLedger> DispatchAsync(IActionResult response)
    {
        var ledger = Substitute.For<IWebhookReplayLedger>();
        ledger.TryClaimAsync(Arg.Any<string>(), Arg.Any<CancellationToken>()).Returns(true);
        using var payload = System.Text.Json.JsonDocument.Parse("{}");
        await WebhookAuthAndAudit.AuditedDispatchAsync(
            Substitute.For<IWebhookEventRepository>(), ledger, NullLogger.Instance, "body-sha256:k", "workflow_run",
            payload, () => Task.FromResult(response), CancellationToken.None);
        return ledger;
    }

    [Fact]
    public async Task ASuccessfulDelivery_IsMarkedHandled_SoItsClaimIsNotJustALease()
    {
        var ledger = await DispatchAsync(new OkResult());

        await ledger.Received(1).MarkHandledAsync("body-sha256:k", Arg.Any<CancellationToken>());
        await ledger.DidNotReceive().ReleaseAsync(Arg.Any<string>(), Arg.Any<CancellationToken>());
    }

    [Fact]
    public async Task AFailedDelivery_IsReleasedNotMarkedHandled()
    {
        var ledger = await DispatchAsync(new StatusCodeResult(500));

        await ledger.DidNotReceive().MarkHandledAsync(Arg.Any<string>(), Arg.Any<CancellationToken>());
        await ledger.Received(1).ReleaseAsync("body-sha256:k", Arg.Any<CancellationToken>());
    }
}
