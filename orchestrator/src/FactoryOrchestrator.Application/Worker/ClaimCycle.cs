using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Worker;

/// <summary>
/// A worker asks for work: lease the oldest queued cycle, then hand back everything the worker
/// would otherwise fetch before its first node (the pin closure and the agent role settings).
/// </summary>
public sealed class ClaimCycleHandler(
    ICycleLeaseRepository leases, IPinSource pins, IAgentConfigClient agents, ILogger<ClaimCycleHandler> log)
{
    public async Task<Maybe<ClaimedCycle>> HandleAsync(string workerId, CancellationToken ct)
    {
        var claim = await leases.ClaimNextAsync(workerId, ct);
        if (claim.HasNoValue)
            return Maybe<ClaimedCycle>.None;
        try
        {
            return await AssembleAsync(claim.Value, ct);
        }
        catch (Exception ex)
        {
            // A cycle the orchestrator could not describe must not sit leased for 90 seconds and
            // then count as a lost worker: give it straight back so the failure is not charged to the run.
            log.LogError(ex, "Run {RunId} cycle {Cycle} claimed but not assembled; releasing the lease", claim.Value.RunId, claim.Value.CycleNumber);
            await leases.ReleaseClaimAsync(new CycleLeaseKey(claim.Value.RunId, claim.Value.CycleNumber, claim.Value.LeaseToken), CancellationToken.None);
            throw;
        }
    }

    private async Task<ClaimedCycle> AssembleAsync(CycleClaim claim, CancellationToken ct)
    {
        var pin = await pins.FetchAsync(claim.PinId, ct);
        var agentConfig = await agents.ListRoleConfigsAsync(ct);
        return new ClaimedCycle(claim, pin, agentConfig);
    }
}
