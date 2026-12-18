using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Worker;

internal static class WorkerFixtures
{
    public static readonly Guid RunId = Guid.Parse("00000000-0000-0000-0000-0000000000a1");
    public static readonly Guid PinId = Guid.Parse("00000000-0000-0000-0000-0000000000b2");
    public static readonly Guid Token = Guid.Parse("00000000-0000-0000-0000-0000000000c3");
    public static readonly CycleLeaseKey Lease = new(RunId, 0, Token);
    public static readonly DateTime Expiry = new(2026, 12, 12, 12, 0, 0, DateTimeKind.Utc);

    public static CycleClaim Claim() => new(
        RunId, 0, Token, Expiry, Guid.NewGuid(), PinId, null, "{}", "{}", "acme/api", "https://example.test/acme/api.git",
        null, null, "add health endpoint", null, null);

    public static PinSnapshot Pin() => new(PinId, "hash-1", """{"id":"p"}""", """{"entry_node":"coder","nodes":[],"edges":[]}""");

    public static NodeCheckpointRequest Checkpoint(string stateJson = "{}", string? metadata = null) => new(
        Lease, "coder", "ok", "wrote code", Expiry, Expiry.AddMinutes(1), "abc123", metadata, "commit", stateJson, null);

    public static CycleCompleteRequest Completion(string outputsJson = "{}") => new(
        Lease, CycleOutcome.Ok, null, null, "END", outputsJson, null, null, 0);

    public static AgentRoleConfig Role(string role) => new(role, role, "prompt", [], "", 0, 120, true, []);
}

internal sealed class StubLeaseRepository : ICycleLeaseRepository
{
    public Maybe<CycleClaim> NextClaim { get; set; } = Maybe<CycleClaim>.None;
    public List<CycleLeaseKey> Released { get; } = [];
    public Result<HeartbeatResult, LeaseFailure> Renewal { get; set; } =
        Result.Success<HeartbeatResult, LeaseFailure>(new HeartbeatResult(false, WorkerFixtures.Expiry));
    public List<NodeCheckpointRequest> Checkpoints { get; } = [];
    public List<SuspendGateRequest> Suspensions { get; } = [];
    public List<(CycleCompleteRequest Request, string ClosureJson)> Completions { get; } = [];
    public Result<CycleCompletion, LeaseFailure> Completion { get; set; } =
        Result.Success<CycleCompletion, LeaseFailure>(new CycleCompletion.ContinuedAsNew(1));

    public Task<Maybe<CycleClaim>> ClaimNextAsync(string workerId, CancellationToken ct = default) => Task.FromResult(NextClaim);

    public Task ReleaseClaimAsync(CycleLeaseKey lease, CancellationToken ct = default)
    {
        Released.Add(lease);
        return Task.CompletedTask;
    }

    public Task<Result<HeartbeatResult, LeaseFailure>> HeartbeatAsync(CycleLeaseKey lease, CancellationToken ct = default) =>
        Task.FromResult(Renewal);

    public Task<Result<HeartbeatResult, LeaseFailure>> CheckpointAsync(NodeCheckpointRequest request, CancellationToken ct = default)
    {
        Checkpoints.Add(request);
        return Task.FromResult(Renewal);
    }

    public Task<UnitResult<LeaseFailure>> SuspendAtGateAsync(SuspendGateRequest request, CancellationToken ct = default)
    {
        Suspensions.Add(request);
        return Task.FromResult(UnitResult.Success<LeaseFailure>());
    }

    public Task<Result<CycleCompletion, LeaseFailure>> CompleteAsync(
        CycleCompleteRequest request, string pinClosureJson, CancellationToken ct = default)
    {
        Completions.Add((request, pinClosureJson));
        return Task.FromResult(Completion);
    }
}

internal sealed class StubPinSource : IPinSource
{
    public Exception? Throws { get; set; }
    public Task<PinSnapshot> FetchAsync(Guid pinId, CancellationToken ct = default) =>
        Throws is null ? Task.FromResult(WorkerFixtures.Pin()) : Task.FromException<PinSnapshot>(Throws);
}

internal sealed class StubAgentConfig : IAgentConfigClient
{
    public Task<AgentRoleConfig?> GetRoleConfigAsync(string role, CancellationToken ct = default) =>
        Task.FromResult<AgentRoleConfig?>(WorkerFixtures.Role(role));
    public Task<IReadOnlyList<AgentRoleConfig>> ListRoleConfigsAsync(CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<AgentRoleConfig>>([WorkerFixtures.Role("coder"), WorkerFixtures.Role("reviewer")]);
}

internal sealed class RecordingFiringStarts : IFiringStarts
{
    public List<FiringStart> Started { get; } = [];
    public Exception? Throws { get; set; }

    public Task StartAsync(IReadOnlyList<FiringStart> starts, CancellationToken ct)
    {
        if (Throws is not null) throw Throws;
        Started.AddRange(starts);
        return Task.CompletedTask;
    }
}

internal sealed class InMemoryRuns : IRunRepository
{
    public Dictionary<Guid, List<RunCycle>> Cycles { get; } = [];
    public Dictionary<Guid, Run> Rows { get; } = [];

    public Task<Maybe<Run>> GetByIdAsync(Guid id, CancellationToken ct = default) =>
        Task.FromResult(Rows.TryGetValue(id, out var run) ? Maybe.From(run) : Maybe<Run>.None);

    public Task<IReadOnlyList<Run>> ListByStatusAsync(RunStatus status, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<Run>>(Rows.Values.Where(r => r.Status == status).ToList());

    public Task<IReadOnlyList<Run>> ListAsync(Guid? taskId = null, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<(IReadOnlyList<Run> Items, int Total)> ListPagedAsync(
        Guid? taskId = null, RunStatus? status = null, int limit = 25, int offset = 0,
        Guid? projectId = null, string? loopRef = null, string? search = null, CancellationToken ct = default) =>
        throw new NotSupportedException();
    public Task<RunStep> AddStepAsync(RunStep step, CancellationToken ct = default) => throw new NotSupportedException();
    public Task UpdateStepAsync(RunStep step, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<Maybe<RunStep>> GetStepAsync(Guid stepId, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<IReadOnlyList<RunStep>> ListStepsAsync(Guid runId, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<bool> SetPrUrlAsync(Guid runId, string? prUrl, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<Maybe<Run>> FindByPrUrlAsync(string prUrl, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<IReadOnlyList<Run>> ListChildrenAsync(Guid parentRunId, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<RunTreeNode?> GetTreeAsync(Guid runId, CancellationToken ct = default) => throw new NotSupportedException();
    public Task<IReadOnlyList<RunCycle>> GetCyclesAsync(Guid runId, CancellationToken ct = default) =>
        Task.FromResult<IReadOnlyList<RunCycle>>(Cycles.TryGetValue(runId, out var cycles) ? cycles : []);
}

internal sealed class RecordingRunControl : IRunControl
{
    public List<(Guid RunId, GateVerdict Verdict)> Resumed { get; } = [];
    public HashSet<Guid> NotWaiting { get; } = [];

    public Task StartQueuedRunAsync(NewQueuedRun run, CancellationToken ct = default) => throw new NotSupportedException();

    public Task<UnitResult<RunControlFailure>> ResumeGateAsync(Guid runId, GateVerdict verdict, CancellationToken ct = default)
    {
        if (NotWaiting.Contains(runId))
            return Task.FromResult(UnitResult.Failure(new RunControlFailure(RunControlFailureKind.NotWaitingForGate, "not waiting")));
        Resumed.Add((runId, verdict));
        return Task.FromResult(UnitResult.Success<RunControlFailure>());
    }

    public Task<Result<RunCancellation, RunControlFailure>> CancelAsync(Guid runId, string reason, CancellationToken ct = default) =>
        throw new NotSupportedException();
}

internal sealed class StubMergeProbe : IPrMergeProbe
{
    public HashSet<string> Merged { get; } = [];
    public HashSet<string> Unreachable { get; } = [];

    public Task<bool> IsMergedAsync(string repo, int prNumber, CancellationToken ct = default)
    {
        var key = $"{repo}#{prNumber}";
        if (Unreachable.Contains(key)) throw new HttpRequestException("github unreachable");
        return Task.FromResult(Merged.Contains(key));
    }
}
