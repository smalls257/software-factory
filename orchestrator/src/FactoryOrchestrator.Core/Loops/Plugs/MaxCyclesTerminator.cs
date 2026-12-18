namespace FactoryOrchestrator.Core.Loops.Plugs;

// Terminator that stops the loop on Failed, at max_cycles cap, or otherwise
// continues. ConvergenceTerminator (Plugs/ConvergenceTerminator.cs) wraps
// this in production to early-exit when a convergence metric stabilizes.
public sealed class MaxCyclesTerminator : ICycleTerminator
{
    public CycleTerminationOutcome Decide(
        CycleResult cycleResult,
        ProjectLoopSnapshot snapshot)
    {
        if (cycleResult.Status == CycleStatus.Failed)
            return new StopLoop(CycleStatus.Failed, cycleResult.Reason);

        var cap = snapshot.CycleConfig.MaxCycles;
        if (cap.HasValue && cycleResult.CycleNumber + 1 >= cap.Value)
            return new StopLoop(CycleStatus.Ok, FinishedReason(cap.Value));

        return new ContinueAsNew(cycleResult.CycleNumber + 1);
    }

    // A one-cycle loop (every build loop) has nothing to converge on, so finishing it is simply
    // "completed"; "max_cycles_reached" read as a run that gave up, and the Studio said
    // "without converging" under a merged pull request.
    private static string FinishedReason(int cap) => cap == 1 ? "completed" : "max_cycles_reached";
}
