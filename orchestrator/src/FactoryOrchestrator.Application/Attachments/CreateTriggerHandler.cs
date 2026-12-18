using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Attachments;

public sealed class CreateTriggerHandler(ITriggerRepository triggers, ITriggerDraftValidator validator)
{
    public async Task<Result<Trigger, TriggerFailure>> HandleAsync(Guid projectId, TriggerDraft draft, CancellationToken ct)
    {
        var valid = await validator.ValidateAsync(projectId, draft, ct);
        if (valid.IsFailure)
            return valid.Error;
        var now = DateTime.UtcNow;
        var trigger = new Trigger(Guid.NewGuid(), projectId, draft.Name, draft.LoopRef, draft.Repo, draft.Bindings,
            draft.Firing, TriggerState.Active, draft.Approval, draft.Concurrency, now, now);
        if (!await triggers.TryInsertAsync(trigger, ct))
            return new TriggerFailure(TriggerError.NameTaken, $"project already has a trigger named '{draft.Name}'");
        return trigger;
    }
}
