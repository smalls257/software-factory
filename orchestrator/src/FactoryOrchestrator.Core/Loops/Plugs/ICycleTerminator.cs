namespace FactoryOrchestrator.Core.Loops.Plugs;

// Decides the outcome of a finished cycle: continue with the next cycle
// number or stop the loop. ConvergenceTerminator decorates an inner
// terminator (MaxCyclesTerminator in production) to add early-exit on a
// stabilized convergence metric.
public interface ICycleTerminator
{
    CycleTerminationOutcome Decide(
        CycleResult cycleResult,
        ProjectLoopSnapshot snapshot);
}
