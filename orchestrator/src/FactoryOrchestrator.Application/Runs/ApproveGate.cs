using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Mediator;

namespace FactoryOrchestrator.Application.Runs;

/// NotWaitingForGate and AlreadyEnded come back as typed failures so a double click or a late
/// webhook is a 409, not a second decision written over the first.
public record ApproveGateCommand(Guid RunId, string? Comment = null, string DecidedBy = "operator")
    : ICommand<UnitResult<RunControlFailure>>;

public record RejectGateCommand(Guid RunId, string? Reason = null, string DecidedBy = "operator")
    : ICommand<UnitResult<RunControlFailure>>;

public sealed class ApproveGateHandler(IRunControl runControl, IAttentionRepository attention)
    : ICommandHandler<ApproveGateCommand, UnitResult<RunControlFailure>>
{
    public ValueTask<UnitResult<RunControlFailure>> Handle(ApproveGateCommand cmd, CancellationToken ct) =>
        GateAnswer.RecordAsync(runControl, attention, cmd.RunId, new GateVerdict(true, cmd.Comment, cmd.DecidedBy), ct);
}

public sealed class RejectGateHandler(IRunControl runControl, IAttentionRepository attention)
    : ICommandHandler<RejectGateCommand, UnitResult<RunControlFailure>>
{
    public ValueTask<UnitResult<RunControlFailure>> Handle(RejectGateCommand cmd, CancellationToken ct) =>
        GateAnswer.RecordAsync(runControl, attention, cmd.RunId, new GateVerdict(false, cmd.Reason ?? "", cmd.DecidedBy), ct);
}

internal static class GateAnswer
{
    // The attention item wait_for_approval raised; it is closed only once the decision is recorded,
    // so a refused answer leaves the operator's prompt standing.
    private const string GateWaitingEvent = "gate_waiting";

    internal static async ValueTask<UnitResult<RunControlFailure>> RecordAsync(
        IRunControl runControl, IAttentionRepository attention, Guid runId, GateVerdict verdict, CancellationToken ct)
    {
        var resumed = await runControl.ResumeGateAsync(runId, verdict, ct);
        if (resumed.IsSuccess)
            await attention.ResolveByRunAndTypeAsync(runId, GateWaitingEvent, verdict.DecidedBy, ct);
        return resumed;
    }
}
