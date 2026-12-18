using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.Http;

namespace FactoryOrchestrator.Api.Controllers;

/// <summary>Translates the worker wire protocol to and from Core's execution types.</summary>
public static class WorkerCycleMapper
{
    public static ClaimedCycleResponse ToClaimResponse(ClaimedCycle claimed)
    {
        var c = claimed.Claim;
        return new ClaimedCycleResponse(
            c.RunId, c.CycleNumber, c.LeaseToken, c.LeaseExpiresAt, c.TaskId, c.PinId, claimed.Pin.ContentHash,
            Raw(claimed.Pin.PinJson), c.ResumeNodeId, Raw(c.StateJson), Raw(c.CarryJson), c.Repo, c.RepoUrl,
            c.SourceBranch, c.ProjectId, c.Description, c.GithubIssueNumber, c.JiraIssueKey,
            claimed.AgentConfig.Select(ToAgentRole).ToList());
    }

    public static Result<NodeCheckpointRequest, LeaseFailure> ToRequest(Guid runId, int cycle, CheckpointBody b)
    {
        if (b.StateJson.ValueKind != JsonValueKind.Object)
            return Fail("state_json must be a JSON object");
        if (b.Metadata is { ValueKind: not JsonValueKind.Object and not JsonValueKind.Null })
            return Fail("metadata must be a JSON object");
        var meta = b.Metadata is { ValueKind: JsonValueKind.Object } m ? m.GetRawText() : null;
        return new NodeCheckpointRequest(
            new CycleLeaseKey(runId, cycle, b.LeaseToken), b.NodeId, b.NodeStatus, b.Output, b.StartedAt, b.CompletedAt,
            b.CommitSha, meta, b.NextNodeId, b.StateJson.GetRawText(), b.PrUrl);
    }

    public static Result<SuspendGateRequest, LeaseFailure> ToRequest(Guid runId, int cycle, SuspendGateBody b) =>
        b.StateJson.ValueKind == JsonValueKind.Object
            ? new SuspendGateRequest(new CycleLeaseKey(runId, cycle, b.LeaseToken), b.GateNodeId, b.StateJson.GetRawText(), b.PrUrl, b.Message)
            : Result.Failure<SuspendGateRequest, LeaseFailure>(new(LeaseFailureKind.InvalidRequest, "state_json must be a JSON object"));

    public static Result<CycleCompleteRequest, LeaseFailure> ToRequest(Guid runId, int cycle, CompleteBody b, DateTimeOffset now)
    {
        if (b.Outputs.ValueKind != JsonValueKind.Object)
            return InvalidCompletion("outputs must be a JSON object");
        if (b.KeptSandbox is { } reported && KeptSandboxRules.CheckReported(reported.Name ?? "", reported.ExpiresAt, now) is { IsFailure: true } bad)
            return InvalidCompletion(bad.Error);
        return new CycleCompleteRequest(
            new CycleLeaseKey(runId, cycle, b.LeaseToken), b.Outcome == "ok" ? CycleOutcome.Ok : CycleOutcome.Failed,
            b.Error, b.FailureReason is { ValueKind: JsonValueKind.Object } fr ? fr.GetRawText() : null,
            b.TerminalNode, b.Outputs.GetRawText(), b.AgentOutput, b.PrUrl, b.DroppedEvents, ToKeptSandbox(b.KeptSandbox));
    }

    public static LeaseRenewalResponse ToRenewalResponse(HeartbeatResult r) => new(r.CancelRequested, r.LeaseExpiresAt);

    public static CompleteResponse ToCompleteResponse(CycleCompletion completion) => completion switch
    {
        CycleCompletion.ContinuedAsNew next => new CompleteResponse("continue", next.NextCycle, null, null),
        CycleCompletion.LoopStopped stop => new CompleteResponse("stop", null, RunStatusWire.ToWire(stop.FinalStatus), stop.Reason, stop.KeptSandboxRecorded),
        _ => throw new ArgumentOutOfRangeException(nameof(completion), completion, "unknown cycle completion"),
    };

    public static int StatusFor(LeaseFailureKind kind) => kind switch
    {
        LeaseFailureKind.CycleNotFound => StatusCodes.Status404NotFound,
        LeaseFailureKind.LeaseLost => StatusCodes.Status409Conflict,
        LeaseFailureKind.RunEnded => StatusCodes.Status409Conflict,
        LeaseFailureKind.InvalidRequest => StatusCodes.Status400BadRequest,
        _ => throw new ArgumentOutOfRangeException(nameof(kind), kind, "unknown lease failure kind"),
    };

    public static WorkerErrorResponse ToErrorResponse(LeaseFailure failure) => new(ErrorName(failure.Kind), failure.Detail);

    private static Result<CycleCompleteRequest, LeaseFailure> InvalidCompletion(string detail) =>
        Result.Failure<CycleCompleteRequest, LeaseFailure>(new(LeaseFailureKind.InvalidRequest, detail));

    // UTC so the stored instant and the marker the worker put in the Codespace name read the same.
    private static KeptSandbox? ToKeptSandbox(KeptSandboxBody? body) =>
        body is null ? null : new KeptSandbox(body.Name, body.ExpiresAt.ToUniversalTime());

    private static Result<NodeCheckpointRequest, LeaseFailure> Fail(string detail) =>
        Result.Failure<NodeCheckpointRequest, LeaseFailure>(new(LeaseFailureKind.InvalidRequest, detail));

    private static string ErrorName(LeaseFailureKind kind) => kind switch
    {
        LeaseFailureKind.CycleNotFound => "cycle_not_found",
        LeaseFailureKind.LeaseLost => "lease_lost",
        LeaseFailureKind.RunEnded => "run_ended",
        LeaseFailureKind.InvalidRequest => "invalid_request",
        _ => throw new ArgumentOutOfRangeException(nameof(kind), kind, "unknown lease failure kind"),
    };

    private static AgentRoleResponse ToAgentRole(AgentRoleConfig r) =>
        new(r.Role, r.DisplayName, r.SystemPrompt, r.TimeoutSeconds, r.IsActive, r.TriggerConfig);

    private static JsonElement Raw(string json)
    {
        using var doc = JsonDocument.Parse(json);
        return doc.RootElement.Clone();
    }
}
