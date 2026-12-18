namespace FactoryOrchestrator.Core.Loops.Plugs;

// Pure function over a finished cycle. Implementations compute the measured
// convergence metric without performing I/O.
public interface IConvergenceMetric
{
    double Compute(CycleResult cycleResult, ProjectLoopSnapshot snapshot);
}
