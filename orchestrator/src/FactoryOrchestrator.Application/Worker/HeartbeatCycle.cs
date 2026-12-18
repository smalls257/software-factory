using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Worker;

/// <summary>Renews a lease and tells the worker whether its run was cancelled while it worked.</summary>
public sealed class HeartbeatCycleHandler(ICycleLeaseRepository leases)
{
    public Task<Result<HeartbeatResult, LeaseFailure>> HandleAsync(CycleLeaseKey lease, CancellationToken ct) =>
        leases.HeartbeatAsync(lease, ct);
}
