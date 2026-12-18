using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Worker;

/// <summary>Records one finished node: its step, any PR it produced, and the cursor a resume starts from.</summary>
public sealed class CheckpointCycleNodeHandler(ICycleLeaseRepository leases)
{
    public async Task<Result<HeartbeatResult, LeaseFailure>> HandleAsync(NodeCheckpointRequest request, CancellationToken ct)
    {
        var invalid = Validate(request);
        if (invalid is not null)
            return Result.Failure<HeartbeatResult, LeaseFailure>(invalid);
        return await leases.CheckpointAsync(request, ct);
    }

    private static LeaseFailure? Validate(NodeCheckpointRequest request) =>
        WorkerRequestValidation.RequireText("node_id", request.NodeId)
        ?? WorkerRequestValidation.RequireText("node_status", request.NodeStatus)
        ?? WorkerRequestValidation.RequireText("state_json", request.StateJson);
}
