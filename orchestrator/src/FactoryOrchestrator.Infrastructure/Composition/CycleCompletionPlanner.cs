using System.Text.Json;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Loops;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Core.Serialization;

namespace FactoryOrchestrator.Infrastructure.Composition;

/// <summary>What one finished cycle is recorded as in run_cycles.</summary>
public sealed record CycleRecord(
    string Status, string? TerminationReason, string? Error, string? ConvergenceMetric, double? ConvergenceValue);

/// <summary>The loop's next move, fully decided before any row is written.</summary>
public abstract record CyclePlan(CycleRecord Record)
{
    public sealed record Continue(int NextCycle, string CarryJson, CycleRecord Cycle) : CyclePlan(Cycle);

    public sealed record Stop(RunStatus FinalStatus, string? RunError, string TerminationReason, CycleRecord Cycle) : CyclePlan(Cycle);
}

/// <summary>
/// Turns "the worker says this cycle finished" into the loop's next move with the existing pure
/// termination rules. Pure on purpose: the transaction that applies the plan needs a database,
/// but the decision itself must be testable with none (Infected Core).
/// </summary>
public static class CycleCompletionPlanner
{
    private const string FailedCycleReason = "cycle_failed";

    public static CyclePlan Plan(
        PinClosure closure, int cycleNumber, CycleCompleteRequest request,
        string priorCarryJson, IReadOnlyList<double> convergenceHistory)
    {
        var outputs = ReadObject(request.OutputsJson);
        var failed = request.Outcome == CycleOutcome.Failed;
        var (outcome, metric) = Judge(closure, cycleNumber, failed, request.Error, outputs, convergenceHistory);
        var record = RecordOf(outcome, metric, request, outputs);
        return outcome is ContinueAsNew next
            ? new CyclePlan.Continue(next.NextCycleNumber, CarryFor(closure, priorCarryJson, outputs), record)
            : StopOf((StopLoop)outcome, record);
    }

    // A convergence metric the loop's author declared wrongly (malformed config, undeclared,
    // missing or non-numeric) is that loop's failure, recorded on the cycle -- not a crash that
    // leaves the lease dangling until it expires.
    private static (CycleTerminationOutcome Outcome, string? Metric) Judge(
        PinClosure closure, int cycleNumber, bool failed, string? error,
        IReadOnlyDictionary<string, object?> outputs, IReadOnlyList<double> history)
    {
        try
        {
            var metric = PinCycleTermination.ConvergenceMetricName(closure);
            return (PinCycleTermination.Decide(closure, cycleNumber, failed, error, outputs, history), metric);
        }
        catch (InvalidOperationException ex)
        {
            return (new StopLoop(CycleStatus.Failed, ex.Message), null);
        }
    }

    private static CycleRecord RecordOf(
        CycleTerminationOutcome outcome, string? metric, CycleCompleteRequest request,
        IReadOnlyDictionary<string, object?> outputs)
    {
        var stop = outcome as StopLoop;
        var failed = stop?.FinalStatus == CycleStatus.Failed || (stop is null && request.Outcome == CycleOutcome.Failed);
        return new CycleRecord(
            failed ? "failed" : "ok",
            stop is null ? null : stop.FinalStatus == CycleStatus.Failed ? FailedCycleReason : stop.Reason,
            failed ? stop?.Reason ?? request.Error : null,
            metric,
            failed || metric is null ? null : Measure(outputs, metric));
    }

    // Recorded when it is a number, left null when the author's output is not one: the stored
    // value is evidence of what the terminator judged, never a reason to fail a cycle that stopped anyway.
    private static double? Measure(IReadOnlyDictionary<string, object?> outputs, string metric) =>
        outputs.TryGetValue(metric, out var raw)
            ? JsonElementUnboxer.Unbox(raw) switch { long l => l, int i => i, double d => d, _ => null }
            : null;

    private static CyclePlan StopOf(StopLoop stop, CycleRecord record) =>
        stop.FinalStatus == CycleStatus.Failed
            ? new CyclePlan.Stop(RunStatus.Failed, stop.Reason ?? "cycle failed", FailedCycleReason, record)
            : new CyclePlan.Stop(RunStatus.Completed, null, stop.Reason ?? "completed", record);

    private static string CarryFor(PinClosure closure, string priorCarryJson, IReadOnlyDictionary<string, object?> outputs) =>
        JsonSerializer.Serialize(DeclaredOutputsCarry.Merge(ReadObject(priorCarryJson), outputs, closure.Outputs ?? []));

    private static IReadOnlyDictionary<string, object?> ReadObject(string json) =>
        JsonSerializer.Deserialize<Dictionary<string, object?>>(json) ?? [];
}
