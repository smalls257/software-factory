using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// NoLoopRef and PinUnresolved are permanent: the same task can never start, so the scheduler fails
/// it. PlacementRefused is permanent too: the task names no sandbox mode or engine the platform can
/// resolve, and retrying changes nothing until someone edits a setting. PinStoreUnavailable is transient: the pin store could not be asked, so the scheduler retries.
/// </summary>
public enum RunStartError { NoLoopRef, PinUnresolved, PinStoreUnavailable, PlacementRefused }

public sealed record RunStartFailure(RunStartError Error, string Detail);

/// <summary>
/// Turns a task the scheduler has claimed (status Running, under its claim) into a queued run:
/// cuts the task's loop pin and writes the run and its first cycle. The run is then picked up by
/// the next worker that claims a cycle.
/// </summary>
public interface ITaskRunStarter
{
    Task<Result<Guid, RunStartFailure>> StartAsync(FactoryTask task, CancellationToken ct = default);
}
