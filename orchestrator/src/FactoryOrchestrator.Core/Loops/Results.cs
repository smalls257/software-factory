using System.Text.Json;

namespace FactoryOrchestrator.Core.Loops;

// Cycle-termination value types consumed by ICycleTerminator and PinCycleTermination.
public enum CycleStatus { Ok, Failed }

public sealed record CycleConfig(
    int? MaxCycles,
    JsonElement? Convergence);

public sealed record ProjectLoopSnapshot(
    Guid Id,
    Guid LoopId,
    int Version,
    CycleConfig CycleConfig);

public abstract record CycleTerminationOutcome;
public sealed record ContinueAsNew(int NextCycleNumber) : CycleTerminationOutcome;
public sealed record StopLoop(CycleStatus FinalStatus, string? Reason) : CycleTerminationOutcome;

public sealed record CycleResult(
    CycleStatus Status,
    string? Reason,
    int CycleNumber);
