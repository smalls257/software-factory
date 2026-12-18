using FactoryOrchestrator.Core;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Attachments;

public sealed record IntakeReport(int Matched, int Started, int Duplicates, int Rejected, int DispatchFailed, int Skipped = 0);

/// Runs beside the legacy ITriggerHandler dispatch, which it does not touch. Paused Triggers
/// are matched too: the decider records skipped_paused, so a paused Trigger's ignored
/// events are visible rather than absent.
public sealed class TriggerEventIntake(
    ITriggerRepository triggers, ITriggerFiringRepository firings, IWebhookReceiptRepository receipts,
    IFiringEngine engine, ILogger<TriggerEventIntake> log)
{
    private enum Disposition { Started, Duplicate, Rejected, DispatchFailed, SkippedUntrusted }

    public async Task<IntakeReport> AcceptAsync(AttachmentEvent evt, string dedupeKey, CancellationToken ct)
    {
        await receipts.RecordAsync(evt.SourceKey, evt.Kind, ct);
        var matching = (await triggers.ListByEventKindAsync(evt.Kind, ct)).Where(t => t.Firing.Matches(evt, t.Repo)).ToList();
        var dispositions = new List<Disposition>();
        foreach (var trigger in matching)
            dispositions.Add(await AcceptContainingFailureAsync(trigger, evt, dedupeKey, ct));
        return new IntakeReport(matching.Count, Count(dispositions, Disposition.Started), Count(dispositions, Disposition.Duplicate),
            Count(dispositions, Disposition.Rejected), Count(dispositions, Disposition.DispatchFailed),
            Count(dispositions, Disposition.SkippedUntrusted));
    }

    // One Trigger's store failure must not starve the Triggers after it. It is counted as
    // DispatchFailed: the event was received but this Trigger's firing could not be carried out.
    private async Task<Disposition> AcceptContainingFailureAsync(Trigger trigger, AttachmentEvent evt, string dedupeKey, CancellationToken ct)
    {
        try { return await AcceptForAsync(trigger, evt, dedupeKey, ct); }
        catch (Exception ex) when (!ex.IsCancellationOf(ct))
        {
            log.LogError(ex, "Trigger intake failed for trigger {TriggerId} on {EventKind} {DedupeKey}", trigger.Id, evt.Kind, dedupeKey);
            return Disposition.DispatchFailed;
        }
    }

    private async Task<Disposition> AcceptForAsync(Trigger trigger, AttachmentEvent evt, string dedupeKey, CancellationToken ct)
    {
        var payload = evt.Fields();
        var firing = NewFiringFor(trigger, evt, dedupeKey, payload);
        if (await firings.TryInsertAsync(firing, ct) == FiringInsert.Duplicate)
        {
            log.LogInformation("Trigger {TriggerId} already fired for {DedupeKey}; duplicate delivery ignored", trigger.Id, dedupeKey);
            return Disposition.Duplicate;
        }
        if (firing.Outcome == FiringOutcome.SkippedUntrustedAuthor)
            return Disposition.SkippedUntrusted;
        if (firing.Outcome == FiringOutcome.RejectedPayload)
            return Disposition.Rejected;
        return await engine.DeliverAsync(trigger.Id, new FiringInput.Fire(firing.Id))
            ? Disposition.Started : Disposition.DispatchFailed;
    }

    // The author check comes first and is recorded, not dropped: an operator must be able to see
    // that an issue was ignored for who wrote it, and why, rather than wonder why nothing ran.
    private static NewFiring NewFiringFor(Trigger trigger, AttachmentEvent evt, string dedupeKey, IReadOnlyDictionary<string, string> payload)
    {
        var (outcome, detail) = Admission(trigger, evt, payload);
        return new NewFiring(Guid.NewGuid(), trigger.Id, $"event:{evt.Kind}", dedupeKey, payload, outcome, detail);
    }

    private static (FiringOutcome Outcome, string? Detail) Admission(Trigger trigger, AttachmentEvent evt, IReadOnlyDictionary<string, string> payload)
    {
        if (trigger.Firing.UntrustedAuthorReason(evt) is { } untrusted)
            return (FiringOutcome.SkippedUntrustedAuthor, untrusted);
        var empty = trigger.UnboundEventFields(payload);
        return empty.Count == 0
            ? (FiringOutcome.Pending, null)
            : (FiringOutcome.RejectedPayload, $"event missing field(s): {string.Join(", ", empty)}");
    }

    private static int Count(List<Disposition> all, Disposition one) => all.Count(d => d == one);
}
