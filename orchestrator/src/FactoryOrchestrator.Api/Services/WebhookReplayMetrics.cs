using System.Diagnostics.Metrics;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// A dropped replay and a legitimate delivery with a byte-identical body look the same from here, so the
/// drop count is the signal an operator watches: a burst means either an attacker or a sender worth fixing.
/// </summary>
internal static class WebhookReplayMetrics
{
    private static readonly Meter Meter = new("FactoryOrchestrator.Webhooks");

    internal static readonly Counter<long> Dropped =
        Meter.CreateCounter<long>("factory.webhook.replays_dropped", description: "Deliveries dropped because an identical signed body already ran");
}
