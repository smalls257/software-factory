using System.Text.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Infrastructure.Persistence;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api")]
public sealed class TriggersController : ControllerBase
{
    [HttpPost("projects/{projectId:guid}/triggers")]
    public async Task<IActionResult> CreateAsync(Guid projectId, [FromBody] TriggerDraftBody body, [FromServices] CreateTriggerHandler handler, CancellationToken ct)
    {
        if (!body.TryToDraft(out var draft, out var problem)) return UnprocessableEntity(new { detail = problem });
        var result = await handler.HandleAsync(projectId, draft, ct);
        return result.IsSuccess ? StatusCode(StatusCodes.Status201Created, TriggerBody.From(result.Value)) : Failure(result.Error);
    }

    [HttpGet("projects/{projectId:guid}/triggers")]
    public async Task<IActionResult> ListAsync(Guid projectId, [FromServices] TriggerOverviewQuery query, CancellationToken ct) =>
        Ok((await query.ListAsync(projectId, ct)).Select(TriggerOverviewBody.From));

    [HttpGet("triggers/{id:guid}")]
    public async Task<IActionResult> GetAsync(Guid id, [FromServices] TriggerOverviewQuery query, CancellationToken ct)
    {
        var overview = await query.GetAsync(id, ct);
        return overview.HasValue ? Ok(TriggerOverviewBody.From(overview.Value)) : NotFound();
    }

    [HttpPatch("triggers/{id:guid}")]
    public async Task<IActionResult> UpdateAsync(Guid id, [FromBody] TriggerPatchBody body, [FromServices] UpdateTriggerHandler handler, CancellationToken ct)
    {
        if (!body.TryToPatch(out var patch, out var problem)) return UnprocessableEntity(new { detail = problem });
        var result = await handler.HandleAsync(id, patch, ct);
        return result.IsSuccess ? Ok(TriggerBody.From(result.Value)) : Failure(result.Error);
    }

    [HttpPost("triggers/{id:guid}/pause")]
    public Task<IActionResult> PauseAsync(Guid id, [FromServices] ChangeTriggerStateHandler handler, CancellationToken ct) => ChangeStateAsync(id, TriggerState.Paused, handler, ct);

    [HttpPost("triggers/{id:guid}/resume")]
    public Task<IActionResult> ResumeAsync(Guid id, [FromServices] ChangeTriggerStateHandler handler, CancellationToken ct) => ChangeStateAsync(id, TriggerState.Active, handler, ct);

    [HttpPost("triggers/{id:guid}/fire")]
    public async Task<IActionResult> FireAsync(Guid id, [FromBody] FireBody body, [FromServices] FireTriggerHandler handler, CancellationToken ct)
    {
        var result = await handler.HandleAsync(id, body.EventFields ?? new Dictionary<string, string>(), body.IdempotencyKey, ct);
        return result.IsSuccess ? Accepted(FiringBody.From(result.Value)) : Failure(result.Error);
    }

    [HttpGet("triggers/{id:guid}/firings")]
    public async Task<IActionResult> ListFiringsAsync(Guid id, [FromQuery] int limit, [FromServices] Core.Interfaces.ITriggerFiringRepository firings, CancellationToken ct) =>
        Ok((await firings.ListForTriggerAsync(id, Math.Clamp(limit == 0 ? 20 : limit, 1, 200), ct)).Select(FiringBody.From));

    [HttpPost("triggers/{id:guid}/firings/{firingId:guid}/approve")]
    public Task<IActionResult> ApproveAsync(Guid id, Guid firingId, [FromServices] DecideApprovalHandler handler, CancellationToken ct) => DecideAsync(id, firingId, ApprovalVerdict.Approve, handler, ct);

    [HttpPost("triggers/{id:guid}/firings/{firingId:guid}/reject")]
    public Task<IActionResult> RejectAsync(Guid id, Guid firingId, [FromServices] DecideApprovalHandler handler, CancellationToken ct) => DecideAsync(id, firingId, ApprovalVerdict.Reject, handler, ct);

    [HttpDelete("triggers/{id:guid}")]
    public async Task<IActionResult> DeleteAsync(Guid id, [FromServices] DeleteTriggerHandler handler, CancellationToken ct)
    {
        var result = await handler.HandleAsync(id, ct);
        return result.IsSuccess ? NoContent() : Failure(result.Error);
    }

    private async Task<IActionResult> ChangeStateAsync(Guid id, TriggerState state, ChangeTriggerStateHandler handler, CancellationToken ct)
    {
        var result = await handler.HandleAsync(id, state, ct);
        return result.IsSuccess ? Ok(TriggerBody.From(result.Value)) : Failure(result.Error);
    }

    private async Task<IActionResult> DecideAsync(Guid id, Guid firingId, ApprovalVerdict verdict, DecideApprovalHandler handler, CancellationToken ct)
    {
        var result = await handler.HandleAsync(id, firingId, verdict, ct);
        return result.IsSuccess ? Accepted() : Failure(result.Error);
    }

    private ObjectResult Failure(TriggerFailure failure) =>
        StatusCode(TriggerErrorHttp.StatusFor(failure.Code), new { error = TriggerWireNames.Of(failure.Code), detail = failure.Detail });
}

public sealed record TriggerDraftBody(
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("loop_ref")] string LoopRef,
    [property: JsonPropertyName("repo")] string Repo,
    [property: JsonPropertyName("bindings")] Dictionary<string, TriggerBinding>? Bindings,
    [property: JsonPropertyName("firing")] FiringSpec Firing,
    [property: JsonPropertyName("approval")] string Approval,
    [property: JsonPropertyName("concurrency")] string Concurrency)
{
    public bool TryToDraft(out TriggerDraft draft, out string? problem)
    {
        draft = null!;
        problem = null;
        try
        {
            draft = new TriggerDraft(Name, LoopRef, Repo, Bindings ?? [], Firing,
                TriggerWireNames.Approval(Approval), TriggerWireNames.Concurrency(Concurrency));
            return true;
        }
        catch (InvalidOperationException)
        {
            problem = $"approval must be none|before_start and concurrency serialize|allow_parallel (got '{Approval}', '{Concurrency}')";
            return false;
        }
    }
}

// Every field optional (spec §6): an absent or null field keeps the stored value.
public sealed record TriggerPatchBody(
    [property: JsonPropertyName("name")] string? Name,
    [property: JsonPropertyName("loop_ref")] string? LoopRef,
    [property: JsonPropertyName("repo")] string? Repo,
    [property: JsonPropertyName("bindings")] Dictionary<string, TriggerBinding>? Bindings,
    [property: JsonPropertyName("firing")] FiringSpec? Firing,
    [property: JsonPropertyName("approval")] string? Approval,
    [property: JsonPropertyName("concurrency")] string? Concurrency)
{
    // Each token is checked on its own so the problem quotes only what the caller sent.
    public bool TryToPatch(out TriggerPatch patch, out string? problem)
    {
        var approval = Parse(Approval, TriggerWireNames.Approval, "approval must be none|before_start");
        var concurrency = Parse(Concurrency, TriggerWireNames.Concurrency, "concurrency must be serialize|allow_parallel");
        var problems = new[] { approval.Problem, concurrency.Problem }.OfType<string>().ToList();
        problem = problems.Count > 0 ? string.Join("; ", problems) : null;
        patch = new TriggerPatch { Name = Name, LoopRef = LoopRef, Repo = Repo, Bindings = Bindings, Firing = Firing,
            Approval = approval.Value, Concurrency = concurrency.Value };
        return problem is null;
    }

    private static (T? Value, string? Problem) Parse<T>(string? token, Func<string, T> parse, string rule) where T : struct
    {
        if (token is null)
            return (null, null);
        try
        {
            return (parse(token), null);
        }
        catch (InvalidOperationException)
        {
            return (null, $"{rule} (got '{token}')");
        }
    }
}

public sealed record FireBody(
    [property: JsonPropertyName("event_fields")] Dictionary<string, string>? EventFields,
    [property: JsonPropertyName("idempotency_key")] string? IdempotencyKey);

public sealed record TriggerBody(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("project_id")] Guid ProjectId,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("loop_ref")] string LoopRef,
    [property: JsonPropertyName("repo")] string Repo,
    [property: JsonPropertyName("bindings")] IReadOnlyDictionary<string, TriggerBinding> Bindings,
    [property: JsonPropertyName("firing")] FiringSpec Firing,
    [property: JsonPropertyName("state")] string State,
    [property: JsonPropertyName("approval")] string Approval,
    [property: JsonPropertyName("concurrency")] string Concurrency)
{
    public static TriggerBody From(Trigger t) => new(t.Id, t.ProjectId, t.Name, t.LoopRef, t.Repo, t.Bindings, t.Firing,
        TriggerWireNames.Of(t.State), TriggerWireNames.Of(t.Approval), TriggerWireNames.Of(t.Concurrency));
}

public sealed record FiringBody(
    [property: JsonPropertyName("id")] Guid Id,
    [property: JsonPropertyName("received_at")] DateTime ReceivedAt,
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("event_payload")] IReadOnlyDictionary<string, string> EventPayload,
    [property: JsonPropertyName("outcome")] string Outcome,
    [property: JsonPropertyName("outcome_detail")] string? OutcomeDetail,
    [property: JsonPropertyName("superseded_by")] Guid? SupersededBy,
    [property: JsonPropertyName("run_id")] Guid? RunId,
    [property: JsonPropertyName("decided_at")] DateTime? DecidedAt)
{
    public static FiringBody From(TriggerFiring f) => new(f.Id, f.ReceivedAt, f.Source, f.EventPayload,
        TriggerWireNames.Of(f.Outcome), f.OutcomeDetail, f.SupersededBy, f.RunId, f.DecidedAt);
}

public sealed record TriggerOverviewBody(
    [property: JsonPropertyName("trigger")] TriggerBody Trigger,
    [property: JsonPropertyName("last_firing")] FiringBody? LastFiring,
    [property: JsonPropertyName("last_event_received")] DateTime? LastEventReceived,
    [property: JsonPropertyName("update_available")] bool? UpdateAvailable,
    [property: JsonPropertyName("latest_version")] int? LatestVersion)
{
    public static TriggerOverviewBody From(TriggerOverview o) => new(TriggerBody.From(o.Trigger),
        o.LastFiring is null ? null : FiringBody.From(o.LastFiring), o.LastEventReceived, o.UpdateAvailable, o.LatestVersion);
}
