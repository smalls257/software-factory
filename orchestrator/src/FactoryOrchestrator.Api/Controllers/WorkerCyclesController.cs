using CSharpFunctionalExtensions;
using FactoryOrchestrator.Api.Security;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Worker;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>
/// The only surface a factory-worker talks to: it dials out over one HTTPS port with an
/// X-Api-Key and is handed a leased cycle. Machine-only: Studio's operator principal is refused here,
/// and naming the policy keeps it that way if the global fallback policy changes.
/// </summary>
[ApiController]
[Authorize(Policy = CallerIdentityRegistration.MachineOnly)]
[Route("api/worker/cycles")]
public sealed class WorkerCyclesController(
    ClaimCycleHandler claim, HeartbeatCycleHandler heartbeat, CheckpointCycleNodeHandler checkpoint,
    SuspendCycleGateHandler suspend, CompleteCycleHandler complete,
    TimeProvider clock, RunTrackerWritebackService? writeback = null) : ControllerBase
{
    [HttpPost("claim")]
    public async Task<IActionResult> Claim([FromBody] ClaimCycleBody body, CancellationToken ct)
    {
        var claimed = await claim.HandleAsync(body.WorkerId, ct);
        return claimed.HasValue ? Ok(WorkerCycleMapper.ToClaimResponse(claimed.Value)) : NoContent();
    }

    [HttpPost("{runId:guid}/{cycle:int}/heartbeat")]
    public async Task<IActionResult> Heartbeat(Guid runId, int cycle, [FromBody] LeaseBody body, CancellationToken ct) =>
        Respond(await heartbeat.HandleAsync(new CycleLeaseKey(runId, cycle, body.LeaseToken), ct), WorkerCycleMapper.ToRenewalResponse);

    [HttpPost("{runId:guid}/{cycle:int}/checkpoint")]
    public async Task<IActionResult> Checkpoint(Guid runId, int cycle, [FromBody] CheckpointBody body, CancellationToken ct)
    {
        var mapped = WorkerCycleMapper.ToRequest(runId, cycle, body);
        return mapped.IsFailure
            ? Failure(mapped.Error)
            : Respond(await checkpoint.HandleAsync(mapped.Value, ct), WorkerCycleMapper.ToRenewalResponse);
    }

    [HttpPost("{runId:guid}/{cycle:int}/suspend-gate")]
    public async Task<IActionResult> SuspendGate(Guid runId, int cycle, [FromBody] SuspendGateBody body, CancellationToken ct)
    {
        var mapped = WorkerCycleMapper.ToRequest(runId, cycle, body);
        if (mapped.IsFailure) return Failure(mapped.Error);
        var suspended = await suspend.HandleAsync(mapped.Value, ct);
        if (suspended.IsSuccess && writeback is not null)
            await writeback.NotifyAsync(runId, RunStatus.WaitingGate, body.PrUrl, body.Message, ct);
        return suspended.IsSuccess ? NoContent() : Failure(suspended.Error);
    }

    [HttpPost("{runId:guid}/{cycle:int}/complete")]
    public async Task<IActionResult> Complete(Guid runId, int cycle, [FromBody] CompleteBody body, CancellationToken ct)
    {
        var mapped = WorkerCycleMapper.ToRequest(runId, cycle, body, clock.GetUtcNow());
        if (mapped.IsFailure) return Failure(mapped.Error);
        var completion = await complete.HandleAsync(mapped.Value, ct);
        if (completion.IsSuccess && completion.Value is CycleCompletion.LoopStopped stopped && writeback is not null)
            await writeback.NotifyAsync(runId, stopped.FinalStatus, body.PrUrl, stopped.Reason, ct);
        return Respond(completion, WorkerCycleMapper.ToCompleteResponse);
    }

    private IActionResult Respond<T, TBody>(Result<T, LeaseFailure> result, Func<T, TBody> toBody) =>
        result.IsSuccess ? Ok(toBody(result.Value)) : Failure(result.Error);

    private ObjectResult Failure(LeaseFailure failure) =>
        StatusCode(WorkerCycleMapper.StatusFor(failure.Kind), WorkerCycleMapper.ToErrorResponse(failure));
}
