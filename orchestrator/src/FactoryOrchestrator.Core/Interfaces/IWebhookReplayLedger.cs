namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Remembers which signed webhook bodies were claimed for handling, in storage of its own. The
/// delivery log (webhook_events) is an observability record that operators prune; a replay defense
/// that lives in it reopens the moment a prune runs, so the keys get their own table and retention.
/// Claiming is one atomic step: a check followed by a later write lets parallel replays all pass the check.
/// </summary>
public interface IWebhookReplayLedger
{
    /// <summary>
    /// Claims the key before the handler runs. True for the one caller that now owns it; false when it is
    /// already handled (inside retention) or claimed by a handler still inside its lease (a replay). A claim
    /// whose handler never reported back, because the process died mid-handler, is reclaimable once its lease runs out.
    /// </summary>
    Task<bool> TryClaimAsync(string replayKey, CancellationToken ct);

    /// <summary>
    /// Records that the handler finished. Only a handled key is held for the full retention; an unfinished
    /// claim must expire, or a crash mid-handler would turn the sender's redelivery into a silent drop.
    /// </summary>
    Task MarkHandledAsync(string replayKey, CancellationToken ct);

    /// <summary>Gives a claim back after its handler failed, so a legitimate redelivery still runs.</summary>
    Task ReleaseAsync(string replayKey, CancellationToken ct);
}
