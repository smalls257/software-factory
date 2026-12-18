using System.Text.Json;

namespace FactoryOrchestrator.Core.Loops.Plugs;

// Decorator over an inner ICycleTerminator. Early-exits with
// StopLoop(Ok, "converged:<metric>") when `metric` stays strictly below
// `threshold` for `window` consecutive cycles.
//
// The decorator never mutates `_history`. The cycle completion planner computes and persists
// the next continuation's history; the decorator only observes.
public sealed class ConvergenceTerminator : ICycleTerminator
{
    private readonly ICycleTerminator _inner;
    private readonly IReadOnlyDictionary<string, IConvergenceMetric> _metrics;
    private readonly IReadOnlyList<double> _history;

    public ConvergenceTerminator(
        ICycleTerminator inner,
        IReadOnlyDictionary<string, IConvergenceMetric> metrics,
        IReadOnlyList<double> prior)
    {
        _inner = inner;
        _metrics = metrics;
        _history = prior;
    }

    public CycleTerminationOutcome Decide(
        CycleResult cycleResult,
        ProjectLoopSnapshot snapshot)
    {
        var innerOutcome = _inner.Decide(cycleResult, snapshot);
        if (innerOutcome is StopLoop)
            return innerOutcome;

        var convergence = snapshot.CycleConfig.Convergence;
        if (!convergence.HasValue)
            return innerOutcome;

        var (metricName, threshold, window) = ReadConfig(convergence.Value);

        if (!_metrics.TryGetValue(metricName, out var metric))
            throw new InvalidOperationException(
                $"unknown convergence metric: {metricName}");

        var currentValue = metric.Compute(cycleResult, snapshot);
        var lookback = BuildLookback(_history, currentValue, window);

        if (lookback.Count == window && lookback.All(v => v < threshold))
            return new StopLoop(CycleStatus.Ok, $"converged:{metricName}");

        return innerOutcome;
    }

    private static (string metric, double threshold, int window) ReadConfig(JsonElement c)
    {
        ConvergenceConfig.Parse(c, out var metric, out var threshold, out var window);
        return (metric, threshold, window);
    }

    private static IReadOnlyList<double> BuildLookback(
        IReadOnlyList<double> prior, double current, int window)
    {
        var combined = new List<double>(prior) { current };
        if (combined.Count <= window) return combined;
        return combined.GetRange(combined.Count - window, window);
    }
}
