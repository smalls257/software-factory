using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Worker;

/// <summary>
/// Parks a cycle at a human gate. The worker has already destroyed its sandbox, so nothing is
/// held while a person decides; the run resumes through <see cref="IRunControl.ResumeGateAsync"/>.
/// </summary>
public sealed class SuspendCycleGateHandler(ICycleLeaseRepository leases)
{
    public async Task<UnitResult<LeaseFailure>> HandleAsync(SuspendGateRequest request, CancellationToken ct)
    {
        var invalid = WorkerRequestValidation.RequireText("gate_node_id", request.GateNodeId)
            ?? WorkerRequestValidation.RequireText("state_json", request.StateJson);
        if (invalid is not null)
            return UnitResult.Failure(invalid);
        return await leases.SuspendAtGateAsync(request, ct);
    }
}
