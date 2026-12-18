using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Exceptions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Runs;

public record RewindRunCommand(
    Guid SourceRunId,
    Guid StepId,
    string StartNode) : ICommand<RewindResult>;

/// NotRunning: the source had already ended, so nothing was cancelled. Superseded: the source
/// was open and is now cancelled, so two runs never share the branch.
public enum SourceSupersession { NotRunning, Superseded }

public sealed record RewindResult(Guid NewRunId, SourceSupersession Source);

public sealed class RewindRunHandler(
    IRunRepository runs,
    ITaskRepository tasks,
    IRunControl runControl,
    ITaskQueue queue,
    IFiringStarts firingStarts,
    ILogger<RewindRunHandler> logger) : ICommandHandler<RewindRunCommand, RewindResult>
{
    private const string SupersededReason = "superseded by rewind";
    private readonly RewindTaskOwnership _ownership = new(queue, logger);

    public async ValueTask<RewindResult> Handle(RewindRunCommand cmd, CancellationToken ct)
    {
        var (source, task, step) = await LoadRewindableAsync(cmd, ct);
        var pin = PinOf(source);
        // Ownership first, queue second, source last: a rewind that cannot take the task would be
        // a second run beside a live one on the same branch, and a queue write that fails must
        // find the source exactly as it was -- and gets its task back with it.
        var takeOver = await _ownership.TakeOverAsync(task, source, ct);
        var newRun = NewRewindRun(source, task, step, cmd.StartNode, takeOver.RewindClaim, pin);
        await QueueOrGiveBackAsync(newRun, takeOver, ct);
        return new RewindResult(newRun.RunId, await SupersedeSourceAsync(source));
    }

    private sealed record Rewindable(Run Source, FactoryTask Task, RunStep Step);

    // Everything a rewind is refused for, before anything is taken or queued.
    private async Task<Rewindable> LoadRewindableAsync(RewindRunCommand cmd, CancellationToken ct)
    {
        if (string.IsNullOrWhiteSpace(cmd.StartNode))
            throw new ArgumentException("A rewind needs the node to start at");
        var source = (await runs.GetByIdAsync(cmd.SourceRunId, ct)).GetValueOrThrow(new KeyNotFoundException($"Run {cmd.SourceRunId} not found"));
        var task = await LoadRerunnableTaskAsync(source.TaskId, ct);
        var step = await LoadOwnCommitStepAsync(cmd.StepId, source, ct);
        return new Rewindable(source, task, step);
    }

    private async Task<FactoryTask> LoadRerunnableTaskAsync(Guid taskId, CancellationToken ct)
    {
        var task = (await tasks.GetByIdAsync(taskId, ct)).GetValueOrThrow(new KeyNotFoundException($"Task {taskId} not found"));
        TriggerFiringTaskRerunException.ThrowIfFiringOwned(task);
        return task;
    }

    // A step of the source run itself, with a commit to go back to.
    private async Task<RunStep> LoadOwnCommitStepAsync(Guid stepId, Run source, CancellationToken ct)
    {
        var step = (await runs.GetStepAsync(stepId, ct)).GetValueOrThrow(new KeyNotFoundException($"Step {stepId} not found"));
        if (step.RunId != source.Id)
            throw new RewindStepNotOfRunException(step.Id, step.RunId, source.Id);
        if (string.IsNullOrEmpty(step.CommitSha))
            throw new InvalidOperationException($"Step {stepId} ({step.NodeName}) has no commit SHA — cannot rewind to it");
        return step;
    }

    // A rewind is "new run, same pin": the source's pin is reused, never re-cut, so the rewound
    // run executes the closure the original did even if the loop has since been republished.
    private static (Guid Id, string Hash) PinOf(Run source) =>
        source.PinId is { } id && source.PinContentHash is { } hash
            ? (id, hash)
            : throw new InvalidOperationException($"Run {source.Id} has no pin, so it cannot be rewound");

    private static NewQueuedRun NewRewindRun(
        Run source, FactoryTask task, RunStep step, string startNode, Guid claim, (Guid Id, string Hash) pin) =>
        new(Guid.NewGuid(), task.Id, claim, pin.Id, pin.Hash,
            RewoundFromRunId: source.Id, RewindToSha: step.CommitSha, StartNode: startNode);

    private async Task QueueOrGiveBackAsync(NewQueuedRun newRun, TaskTakeOver takeOver, CancellationToken ct)
    {
        try
        {
            await runControl.StartQueuedRunAsync(newRun, ct);
        }
        catch
        {
            await _ownership.GiveBackAsync(takeOver);
            throw;
        }
    }

    // The rewind is queued and owns the task; the source's worker learns of the cancel on its
    // next heartbeat. Not under the request's token: a client that gives up now must not leave
    // a queued rewind beside a live source.
    private async Task<SourceSupersession> SupersedeSourceAsync(Run source)
    {
        if (RunStatusWire.IsTerminal(source.Status))
            return SourceSupersession.NotRunning;
        var cancelled = await runControl.CancelAsync(source.Id, SupersededReason, CancellationToken.None);
        if (cancelled.IsFailure)
            return EndedBeforeSupersede(source.Id, cancelled.Error);
        await RunStepHelpers.CloseOpenStepsAsync(source.Id, "cancelled", runs, CancellationToken.None);
        await firingStarts.StartAfterCancelAsync(cancelled.Value, logger, CancellationToken.None);
        return SourceSupersession.Superseded;
    }

    // The source ended between the read and the cancel: it is no longer a run to supersede.
    private SourceSupersession EndedBeforeSupersede(Guid sourceId, RunControlFailure failure)
    {
        logger.LogInformation("Source run {RunId} was not cancelled by its rewind: {Kind} ({Detail})", sourceId, failure.Kind, failure.Detail);
        return SourceSupersession.NotRunning;
    }
}
