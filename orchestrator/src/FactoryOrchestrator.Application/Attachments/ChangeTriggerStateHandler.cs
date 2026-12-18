using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Attachments;

// Pause is only a stored state: the decider reads it on every decision, so there
// is no signal to send and no second copy of the state to drift. It writes the state alone
// so a concurrent PATCH cannot be undone by it, nor undo it.
public sealed class ChangeTriggerStateHandler(ITriggerRepository triggers)
{
    // Setting the state of a missing row is a no-op, so the read after it is the existence check;
    // it also returns any PATCH that landed meanwhile rather than a stale copy.
    public async Task<Result<Trigger, TriggerFailure>> HandleAsync(Guid triggerId, TriggerState state, CancellationToken ct)
    {
        await triggers.SetStateAsync(triggerId, state, ct);
        var current = await triggers.GetAsync(triggerId, ct);
        if (current.HasNoValue)
            return new TriggerFailure(TriggerError.TriggerNotFound, $"trigger {triggerId} not found");
        return current.Value;
    }
}
