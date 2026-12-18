using System.Text.Json;
using FactoryOrchestrator.Core.Loops;
using FactoryOrchestrator.Core.Loops.Plugs;
using FactoryOrchestrator.Core.Serialization;

namespace FactoryOrchestrator.Infrastructure.Composition;

/// <summary>
/// Decides whether a pin's run continues, using MaxCyclesTerminator and
/// ConvergenceTerminator.
/// </summary>
public static class PinCycleTermination
{
    public static CycleTerminationOutcome Decide(
        PinClosure closure, int cycleNumber, bool cycleFailed, string? failureReason,
        IReadOnlyDictionary<string, object?> cycleOutputs, IReadOnlyList<double> convergenceHistory)
    {
        var snapshot = SnapshotFor(closure);
        var result = new CycleResult(
            cycleFailed ? CycleStatus.Failed : CycleStatus.Ok, failureReason, cycleNumber);
        var terminator = new ConvergenceTerminator(
            new MaxCyclesTerminator(), MetricsFor(closure, cycleOutputs), convergenceHistory);
        return terminator.Decide(result, snapshot);
    }

    public static IReadOnlyList<double> NextHistory(
        PinClosure closure, IReadOnlyDictionary<string, object?> cycleOutputs,
        IReadOnlyList<double> priorHistory)
    {
        var metricName = ConvergenceMetricName(closure);
        if (metricName is null) return priorHistory;
        return [.. priorHistory, DeclaredOutputMetric.Read(cycleOutputs, metricName)];
    }

    // The cycle budget is the only field either terminator reads off the snapshot.
    private static ProjectLoopSnapshot SnapshotFor(PinClosure closure) =>
        new(Guid.Empty, Guid.Empty, 0, CycleConfigFor(closure));

    private static CycleConfig CycleConfigFor(PinClosure closure)
    {
        var repeat = closure.RepeatConfig;
        if (repeat is null || repeat.Value.ValueKind != JsonValueKind.Object)
            // No repeat_config means "runs once" (migration 044's stated reason for
            // the column having no default) -- a budget of 1, not an unbounded loop.
            return new CycleConfig(1, null);
        return new CycleConfig(
            repeat.Value.TryGetProperty("max_cycles", out var max) && max.ValueKind == JsonValueKind.Number
                ? max.GetInt32() : null,
            repeat.Value.TryGetProperty("convergence", out var conv) ? conv : null);
    }

    /// <summary>
    /// The declared output the convergence terminator measures, or null when the loop
    /// declares no convergence. Internal rather than private because the cycle record
    /// stores the measured value, and a stored number without the name of what was
    /// measured is uninterpretable.
    /// </summary>
    internal static string? ConvergenceMetricName(PinClosure closure)
    {
        var convergence = CycleConfigFor(closure).Convergence;
        if (!convergence.HasValue) return null;
        ConvergenceConfig.Parse(convergence.Value, out var metric, out _, out _);
        return metric;
    }

    // The metric registry is exactly the declared outputs: a metric's name IS
    // the output name it reads. Convergence cannot observe state the author did
    // not declare -- the same rule .outputs() sets for the carry -- and an
    // undeclared name falls through to ConvergenceTerminator's own "unknown
    // convergence metric" throw rather than needing a second error path.
    private static IReadOnlyDictionary<string, IConvergenceMetric> MetricsFor(
        PinClosure closure, IReadOnlyDictionary<string, object?> cycleOutputs) =>
        (closure.Outputs ?? []).ToDictionary(
            name => name,
            name => (IConvergenceMetric)new DeclaredOutputMetric(cycleOutputs, name));
}

/// <summary>
/// Reads one declared output of the cycle that just finished. Pure over that
/// cycle's outputs, which is what IConvergenceMetric asks for -- the interface's
/// CycleResult/ProjectLoopSnapshot parameters carry no pin-tier meaning, so this
/// implementation reads the outputs it was constructed with instead.
/// </summary>
public sealed class DeclaredOutputMetric(
    IReadOnlyDictionary<string, object?> cycleOutputs, string name) : IConvergenceMetric
{
    public double Compute(CycleResult cycleResult, ProjectLoopSnapshot snapshot) =>
        Read(cycleOutputs, name);

    public static double Read(IReadOnlyDictionary<string, object?> outputs, string name)
    {
        if (!outputs.TryGetValue(name, out var raw))
            throw new InvalidOperationException(
                $"convergence metric '{name}' is declared but the cycle produced no value for it");
        return JsonElementUnboxer.Unbox(raw) switch
        {
            long l => l,
            double d => d,
            int i => i,
            var other => throw new InvalidOperationException(
                $"convergence metric '{name}' is {other?.GetType().Name ?? "null"}, not a number"),
        };
    }
}
