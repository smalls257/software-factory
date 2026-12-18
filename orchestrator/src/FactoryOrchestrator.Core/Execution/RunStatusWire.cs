using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>The runs.status column's vocabulary, so no caller hand-writes the strings.</summary>
public static class RunStatusWire
{
    public static string ToWire(RunStatus status) => status switch
    {
        RunStatus.Queued => "queued",
        RunStatus.Running => "running",
        RunStatus.WaitingGate => "waiting_gate",
        RunStatus.Completed => "completed",
        RunStatus.Failed => "failed",
        RunStatus.Cancelled => "cancelled",
        _ => throw new ArgumentOutOfRangeException(nameof(status), status, "unknown run status"),
    };

    public static Result<RunStatus> Parse(string wire) => wire switch
    {
        "queued" => RunStatus.Queued,
        "running" => RunStatus.Running,
        "waiting_gate" => RunStatus.WaitingGate,
        "completed" => RunStatus.Completed,
        "failed" => RunStatus.Failed,
        "cancelled" => RunStatus.Cancelled,
        _ => Result.Failure<RunStatus>($"unknown runs.status '{wire}'"),
    };

    public static bool IsTerminal(RunStatus status) =>
        status is RunStatus.Completed or RunStatus.Failed or RunStatus.Cancelled;
}
