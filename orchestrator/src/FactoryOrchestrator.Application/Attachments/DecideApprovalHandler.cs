using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Attachments;

public enum ApprovalVerdict { Approve, Reject }

public sealed class DecideApprovalHandler(ITriggerFiringRepository firings, IFiringEngine engine)
{
    // The row check covers the common case: a stale click gets a clear 409. A firing superseded
    // between this check and the decision — by a newer Fire, or by the serialize collapse of
    // leftover approvals (FiringDecider.CollapseAwaitingUnderSerialize) — still answers 202,
    // because the delivery is only a request: FiringDecider ignores a decision on a firing it no
    // longer holds, and the row reads `superseded`, naming the newer firing — the truth the
    // operator sees on refresh. Rejecting here would need the decision itself, which is only
    // made under the Trigger's row lock.
    public async Task<UnitResult<TriggerFailure>> HandleAsync(Guid triggerId, Guid firingId, ApprovalVerdict verdict, CancellationToken ct)
    {
        var firing = await firings.GetAsync(firingId, ct);
        if (firing.HasNoValue || firing.Value.TriggerId != triggerId)
            return UnitResult.Failure(new TriggerFailure(TriggerError.FiringNotFound, $"firing {firingId} not found on trigger {triggerId}"));
        if (firing.Value.Outcome != FiringOutcome.AwaitingApproval)
            return UnitResult.Failure(new TriggerFailure(TriggerError.NotAwaitingApproval, $"firing is {firing.Value.Outcome}, not awaiting approval"));
        FiringInput input = verdict == ApprovalVerdict.Approve ? new FiringInput.Approve(firingId) : new FiringInput.Reject(firingId);
        return await engine.DeliverAsync(triggerId, input)
            ? UnitResult.Success<TriggerFailure>()
            : UnitResult.Failure(new TriggerFailure(TriggerError.SchedulingUnavailable, "the decision could not be recorded; try again"));
    }
}
