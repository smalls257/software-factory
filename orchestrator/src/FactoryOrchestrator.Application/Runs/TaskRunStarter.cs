using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Runs;

/// <summary>
/// Turns a task the scheduler claimed into a queued run. The failures are values, not throws:
/// the scheduler must roll the claim back with a stated reason, never leave the task Running
/// with no run to release it.
/// </summary>
public sealed class TaskRunStarter(
    IPinResolver pins, IRunControl runControl, IRunPlacementResolver placements, IProjectRepository projects,
    ILogger<TaskRunStarter> logger) : ITaskRunStarter
{
    private const string TaskNamespace = "local";

    public async Task<Result<Guid, RunStartFailure>> StartAsync(FactoryTask task, CancellationToken ct = default)
    {
        if (string.IsNullOrWhiteSpace(task.LoopRef))
            return Failure(RunStartError.NoLoopRef, $"task {task.Id} has no loop ref to run");
        var parameters = LoopParamsJson.Parse(task.LoopParamsJson);
        if (parameters.IsFailure)
            return Failure(RunStartError.PinUnresolved, parameters.Error);
        var placed = await PlaceAsync(task, parameters.Value, ct);
        if (placed.IsFailure)
            return Result.Failure<Guid, RunStartFailure>(placed.Error);
        var pin = await CutPinAsync(task.LoopRef, placed.Value, ct);
        return pin.IsFailure ? Result.Failure<Guid, RunStartFailure>(pin.Error) : await QueueRunAsync(task, pin.Value, ct);
    }

    // A task stored before engine choice has no engine (and maybe no sandbox mode) in its params:
    // they are resolved now, by the same rule as a fresh submission, so the pin always carries both.
    private async Task<Result<IReadOnlyDictionary<string, object?>, RunStartFailure>> PlaceAsync(
        FactoryTask task, IReadOnlyDictionary<string, object?> parameters, CancellationToken ct)
    {
        var request = await PlacementRequestForAsync(task, parameters, ct);
        var placement = await placements.ResolveAsync(request, ct);
        if (placement.IsFailure)
            return Result.Failure<IReadOnlyDictionary<string, object?>, RunStartFailure>(
                new RunStartFailure(RunStartError.PlacementRefused, $"task {task.Id} could not be placed: {placement.Error}"));
        logger.LogInformation("Task {TaskId} placed: sandbox_mode={SandboxMode} engine={Engine} engine_source={EngineSource}",
            task.Id, placement.Value.SandboxMode, placement.Value.Engine, placement.Value.EngineSourceWire);
        return placement.Value.ApplyTo(parameters);
    }

    private async Task<PlacementRequest> PlacementRequestForAsync(
        FactoryTask task, IReadOnlyDictionary<string, object?> parameters, CancellationToken ct)
    {
        var project = task.ProjectId is { } projectId ? await projects.GetByIdAsync(projectId, ct) : default;
        return new PlacementRequest(
            PlacementParams.TextOf(parameters, PlacementParams.SandboxMode),
            PlacementParams.TextOf(parameters, PlacementParams.Engine),
            project.HasValue ? project.Value.DefaultEngine : null,
            project.HasValue ? project.Value.Name : "(no project)");
    }

    private async Task<Result<Guid, RunStartFailure>> QueueRunAsync(FactoryTask task, PinResolution pin, CancellationToken ct)
    {
        var runId = Guid.NewGuid();
        await runControl.StartQueuedRunAsync(new NewQueuedRun(runId, task.Id, task.ClaimId, pin.PinId, pin.ContentHash), ct);
        return runId;
    }

    private async Task<Result<PinResolution, RunStartFailure>> CutPinAsync(
        string loopRef, IReadOnlyDictionary<string, object?> parameters, CancellationToken ct)
    {
        try
        {
            return await pins.ResolveAsync(loopRef, TaskNamespace, parameters, ct);
        }
        catch (KeyNotFoundException ex)
        {
            return Result.Failure<PinResolution, RunStartFailure>(
                new RunStartFailure(RunStartError.PinUnresolved, $"loop {loopRef} did not resolve to a pin: {ex.Message}"));
        }
        catch (PinStoreUnavailableException ex)
        {
            return Result.Failure<PinResolution, RunStartFailure>(
                new RunStartFailure(RunStartError.PinStoreUnavailable, $"pin store unavailable for loop {loopRef}: {ex.Message}"));
        }
    }

    private static Result<Guid, RunStartFailure> Failure(RunStartError error, string detail) =>
        Result.Failure<Guid, RunStartFailure>(new RunStartFailure(error, detail));
}
