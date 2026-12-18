using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Runs;

// A submission resolved far enough that starting its run is the only step left. ReusedTask is
// null for a fresh submission: its row is written only once nothing can reject it any more.
internal sealed record PreparedSubmission(
    Guid ProjectId,
    SubmitRunRequest EffectiveRequest,
    FactoryTask? ReusedTask,
    ResolvedSubmission Resolved,
    RunPlacement Placement);

/// The ids a repeatable submission is idempotent on: its own (fresh) task, and its run.
/// TriggerFiringId marks the task as that firing's, so no requeue runs it behind the firing.
public sealed record SubmissionIdentity(Guid TaskId, Guid RunId, Guid? TriggerFiringId = null);

public sealed class SubmitRunHandler(
    IProjectRepository projects,
    ISubmissionResolver resolver,
    ILoopBindingResolver loopBindings,
    IRunPlacementResolver placements,
    ISubmittedRunTasks runTasks,
    IRunControl runControl,
    IRunRepository runs,
    ILogger<SubmitRunHandler> logger)
{
    public Task<Result<SubmitRunResult, SubmitRunFailure>> HandleAsync(SubmitRunRequest req, CancellationToken ct) =>
        HandleAsync(req, identity: null, ct);

    /// identity: the task and run ids a caller that may repeat the same submission (a Trigger
    /// firing's retry) needs it idempotent on. A repeat reports the run the first attempt
    /// started instead of starting another. Not on SubmitRunRequest: no HTTP client may choose them.
    public async Task<Result<SubmitRunResult, SubmitRunFailure>> HandleAsync(
        SubmitRunRequest req, SubmissionIdentity? identity, CancellationToken ct)
    {
        if (identity is not null && await FindStartedAsync(identity, ct) is { } started)
            return started;
        var runId = identity?.RunId ?? Guid.NewGuid();
        var prepared = await PrepareAsync(req, runId, ct);
        if (prepared.IsFailure)
            return Result.Failure<SubmitRunResult, SubmitRunFailure>(prepared.Error);
        var committed = await runTasks.CommitAsync(
            prepared.Value.EffectiveRequest, prepared.Value.ProjectId, prepared.Value.ReusedTask, identity, ct);
        if (committed.IsFailure)
            return Result.Failure<SubmitRunResult, SubmitRunFailure>(committed.Error);
        return await StartRunAsync(prepared.Value.Resolved, prepared.Value.Placement, committed.Value, runId, ct);
    }

    private async Task<SubmitRunResult?> FindStartedAsync(SubmissionIdentity identity, CancellationToken ct)
    {
        var existing = await runs.GetByIdAsync(identity.RunId, ct);
        return existing.HasValue ? ResultFor(existing.Value.Id, existing.Value.TaskId) : null;
    }

    // Every check that can reject the submission, before any task row is written or moved:
    // a rejected submission must leave no task behind -- and, since a submitted run's task is
    // Running (SubmittedRunTasks.CommitAsync), none stuck Running with no run to release it.
    private async Task<Result<PreparedSubmission, SubmitRunFailure>> PrepareAsync(SubmitRunRequest req, Guid runId, CancellationToken ct)
    {
        var project = await projects.GetByNameAsync(req.Project, ct);
        if (project.HasNoValue)
            return Result.Failure<PreparedSubmission, SubmitRunFailure>(SubmitRunError.ProjectNotFound);
        var withDefaults = ApplyProjectDefaults(req, project.Value);
        var placement = await placements.ResolveAsync(withDefaults.PlacementRequestFor(project.Value), ct);
        if (placement.IsFailure)
            return Result.Failure<PreparedSubmission, SubmitRunFailure>(placement.Error);
        var placed = withDefaults with { SandboxMode = placement.Value.SandboxMode, Engine = placement.Value.Engine };
        var effectiveReq = await ResolveLoopBindingAsync(placed, runId, ct);
        if (effectiveReq.IsFailure)
            return Result.Failure<PreparedSubmission, SubmitRunFailure>(effectiveReq.Error);
        return await PrepareResolvedAsync(project.Value.Id, effectiveReq.Value, placement.Value, ct);
    }

    private async Task<Result<PreparedSubmission, SubmitRunFailure>> PrepareResolvedAsync(
        Guid projectId, SubmitRunRequest effectiveReq, RunPlacement placement, CancellationToken ct)
    {
        var reused = await runTasks.FindToReuseAsync(effectiveReq, projectId, ct);
        if (reused.IsFailure)
            return Result.Failure<PreparedSubmission, SubmitRunFailure>(reused.Error);
        var resolved = await resolver.ResolveAsync(effectiveReq, ct);
        if (resolved.IsFailure)
            return Result.Failure<PreparedSubmission, SubmitRunFailure>(resolved.Error);
        return new PreparedSubmission(projectId, effectiveReq, reused.Value, resolved.Value, placement);
    }

    // Before the task is found or written and the pin is cut, so all three record the exact ref.
    private async Task<Result<SubmitRunRequest, SubmitRunFailure>> ResolveLoopBindingAsync(
        SubmitRunRequest req, Guid runId, CancellationToken ct)
    {
        var exactLoop = await loopBindings.ResolveAsync(req.Loop, runId, ct);
        return exactLoop.IsSuccess
            ? req with { Loop = exactLoop.Value }
            : Result.Failure<SubmitRunRequest, SubmitRunFailure>(exactLoop.Error);
    }

    private static SubmitRunRequest ApplyProjectDefaults(SubmitRunRequest req, Project project)
    {
        var effectiveLoop = string.IsNullOrWhiteSpace(req.Loop) ? project.DefaultLoopRef : req.Loop;
        var effectiveParams = MergeParams(project.SlotOverrides, req.Params);
        return req with { Loop = effectiveLoop, Params = effectiveParams };
    }

    private static IReadOnlyDictionary<string, object?>? MergeParams(
        IReadOnlyDictionary<string, object?>? projectSlots,
        IReadOnlyDictionary<string, object?>? callerParams)
    {
        if (projectSlots is not { Count: > 0 })
            return callerParams;
        var merged = new Dictionary<string, object?>(projectSlots);
        if (callerParams is null) return merged;
        foreach (var (key, value) in callerParams)
            merged[key] = value;
        return merged;
    }

    private async Task<Result<SubmitRunResult, SubmitRunFailure>> StartRunAsync(
        ResolvedSubmission pin, RunPlacement placement, CommittedTask committed, Guid runId, CancellationToken ct)
    {
        var run = new NewQueuedRun(runId, committed.Task.Id, committed.Submission, pin.PinId, pin.PinContentHash);
        try
        {
            await runControl.StartQueuedRunAsync(run, ct);
        }
        catch (Exception ex)
        {
            await ReleaseUnlessStartedAsync(committed, runId, ex);
            throw;
        }
        LogPlacement(runId, placement);
        return ResultFor(runId, committed.Task.Id, placement);
    }

    // Where the engine came from is not in the pin, so this line is the only record of it.
    private void LogPlacement(Guid runId, RunPlacement placement) =>
        logger.LogInformation("Run {RunId} placed: sandbox_mode={SandboxMode} engine={Engine} engine_source={EngineSource}",
            runId, placement.SandboxMode, placement.Engine, placement.EngineSourceWire);

    // A start that threw may still have committed (a connection lost after the transaction):
    // releasing the task under a live run would free its slot while the run executes. So the
    // run row is asked for first; only when it is absent, or cannot be asked, does the outcome
    // decide -- absent releases the task, unknown leaves it Running for the orphan sweep.
    private async Task ReleaseUnlessStartedAsync(CommittedTask committed, Guid runId, Exception cause)
    {
        try
        {
            if ((await runs.GetByIdAsync(runId, CancellationToken.None)).HasValue)
            {
                logger.LogError(cause, "Start of run {RunId} threw but the run exists; task {TaskId} left Running", runId, committed.Task.Id);
                return;
            }
        }
        catch (Exception lookup)
        {
            logger.LogError(lookup, "Run {RunId} could not be looked up after its start failed ({Cause}); task {TaskId} left Running for the orphan sweep",
                runId, cause.Message, committed.Task.Id);
            return;
        }
        await runTasks.ReleaseUnstartedAsync(committed, $"{cause.GetType().Name}: {cause.Message}");
    }

    private static SubmitRunResult ResultFor(Guid runId, Guid taskId, RunPlacement? placement = null) =>
        new(runId, taskId, $"/runs/{runId}", placement);
}
