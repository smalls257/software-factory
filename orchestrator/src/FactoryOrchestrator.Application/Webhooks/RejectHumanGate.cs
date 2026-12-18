using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Webhooks;

public record RejectHumanGateCommand(string HeadRef, string Reason) : ICommand;

public sealed class RejectHumanGateHandler(
    IRunRepository runs,
    IMediator mediator,
    ILogger<RejectHumanGateHandler> logger) : ICommandHandler<RejectHumanGateCommand>
{
    public async ValueTask<Unit> Handle(RejectHumanGateCommand cmd, CancellationToken ct)
    {
        var taskId = ParseTaskIdFromBranch(cmd.HeadRef);
        if (taskId is null) return Unit.Value;

        var (waiting, _) = await runs.ListPagedAsync(taskId, RunStatus.WaitingGate, limit: 1, ct: ct);
        var run = waiting.FirstOrDefault();
        if (run is null)
        {
            // Review feedback that lands before the run reaches its gate has nothing to answer.
            logger.LogWarning("PR review: no run waiting at a gate for branch {Branch} — feedback dropped", cmd.HeadRef);
            return Unit.Value;
        }

        var rejected = await mediator.Send(new RejectGateCommand(run.Id, cmd.Reason, "github"), ct);
        if (rejected.IsFailure)
            logger.LogWarning("Review could not reject the gate of run {RunId}: {Kind} ({Detail})", run.Id, rejected.Error.Kind, rejected.Error.Detail);
        else
            logger.LogInformation("Rejected human gate for run {RunId} (branch: {Branch})", run.Id, cmd.HeadRef);
        return Unit.Value;
    }

    /// <summary>
    /// Parses the task ID from a branch name.
    /// Supports both formats:
    ///   agent/{taskId}/{slug}   (new)
    ///   agent/{taskId}-{slug}   (legacy — taskId is first 36 chars)
    /// </summary>
    public static Guid? ParseTaskIdFromBranch(string headRef)
    {
        var parts = headRef.Split('/');
        if (parts.Length < 2) return null;

        if (Guid.TryParse(parts[1], out var taskId))
            return taskId;

        if (parts[1].Length >= 36 && Guid.TryParse(parts[1][..36], out var legacyId))
            return legacyId;

        return null;
    }
}
