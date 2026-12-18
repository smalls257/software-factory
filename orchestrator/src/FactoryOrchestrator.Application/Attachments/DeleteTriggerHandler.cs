using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Attachments;

public sealed class DeleteTriggerHandler(ITriggerRepository triggers, ITriggerFiringRepository firings)
{
    public async Task<UnitResult<TriggerFailure>> HandleAsync(Guid triggerId, CancellationToken ct)
    {
        if ((await triggers.GetAsync(triggerId, ct)).HasNoValue)
            return UnitResult.Failure(new TriggerFailure(TriggerError.TriggerNotFound, $"trigger {triggerId} not found"));
        if (await firings.HasUnfinishedWorkAsync(triggerId, ct))
            return UnitResult.Failure(new TriggerFailure(TriggerError.TriggerBusy, "a run is in flight or a firing awaits approval; pause and let it finish"));
        await triggers.DeleteAsync(triggerId, ct);
        return UnitResult.Success<TriggerFailure>();
    }
}
