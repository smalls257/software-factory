using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Attachments;

/// Manual firing — allowed on any Trigger, event-fired ones included; it is the seam a later
/// backfill uses. from_event bindings must be satisfied by the caller's event_fields.
public sealed class FireTriggerHandler(
    ITriggerRepository triggers, ITriggerFiringRepository firings, IFiringEngine engine)
{
    public async Task<Result<TriggerFiring, TriggerFailure>> HandleAsync(
        Guid triggerId, IReadOnlyDictionary<string, string> eventFields, string? idempotencyKey, CancellationToken ct)
    {
        var trigger = await triggers.GetAsync(triggerId, ct);
        if (trigger.HasNoValue)
            return new TriggerFailure(TriggerError.TriggerNotFound, $"trigger {triggerId} not found");
        var missing = trigger.Value.UnboundEventFields(eventFields);
        var firing = NewManualFiring(triggerId, eventFields, idempotencyKey, missing);
        if (await firings.TryInsertAsync(firing, ct) == FiringInsert.Duplicate)
            return new TriggerFailure(TriggerError.DuplicateFiring, $"idempotency key '{idempotencyKey}' was already fired");
        if (missing.Count > 0)
            return new TriggerFailure(TriggerError.MissingEventField, firing.OutcomeDetail!);
        if (!await engine.DeliverAsync(triggerId, new FiringInput.Fire(firing.Id)))
            return new TriggerFailure(TriggerError.SchedulingUnavailable, "firing recorded as dispatch_failed");
        return (await firings.GetAsync(firing.Id, ct)).Value;
    }

    private static NewFiring NewManualFiring(Guid triggerId, IReadOnlyDictionary<string, string> fields, string? key, IReadOnlyList<string> missing) => new(
        Guid.NewGuid(), triggerId, "manual", key ?? Guid.NewGuid().ToString(), fields,
        missing.Count == 0 ? FiringOutcome.Pending : FiringOutcome.RejectedPayload,
        missing.Count == 0 ? null : $"missing event field(s): {string.Join(", ", missing)}");
}
