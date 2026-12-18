using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using Mediator;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Runs;

public enum ReleaseFailureKind { RunNotFound, NothingKept, HostRefused }

public sealed record ReleaseFailure(ReleaseFailureKind Kind, string Detail);

public sealed record ReleasedSandbox(string Name, SandboxRelease Outcome);

/// Failure is typed: RunNotFound (404), NothingKept (409) and HostRefused (502, the record is
/// left in place because the sandbox may still be alive and billing).
public record ReleaseKeptSandboxCommand(Guid RunId) : ICommand<Result<ReleasedSandbox, ReleaseFailure>>;

public sealed class ReleaseKeptSandboxHandler(
    IRunRepository runs,
    IKeptSandboxStore store,
    IKeptSandboxHost host,
    TimeProvider clock,
    ILogger<ReleaseKeptSandboxHandler> logger) : ICommandHandler<ReleaseKeptSandboxCommand, Result<ReleasedSandbox, ReleaseFailure>>
{
    public async ValueTask<Result<ReleasedSandbox, ReleaseFailure>> Handle(ReleaseKeptSandboxCommand cmd, CancellationToken ct)
    {
        logger.LogInformation("Releasing the kept sandbox of run {RunId}", cmd.RunId);
        if ((await runs.GetByIdAsync(cmd.RunId, ct)).HasNoValue)
            return Refuse(cmd.RunId, ReleaseFailureKind.RunNotFound, $"run {cmd.RunId} not found");
        var kept = await store.FindAsync(cmd.RunId, ct);
        if (kept.HasNoValue)
            return Refuse(cmd.RunId, ReleaseFailureKind.NothingKept, $"run {cmd.RunId} has no kept sandbox");
        return await ReleaseAsync(cmd.RunId, kept.Value, ct);
    }

    private async Task<Result<ReleasedSandbox, ReleaseFailure>> ReleaseAsync(Guid runId, KeptSandbox kept, CancellationToken ct)
    {
        var released = await host.ReleaseAsync(runId, kept, ct);
        if (released.IsFailure)
            return Refuse(runId, ReleaseFailureKind.HostRefused, released.Error);
        var outcome = SettleNotVisible(released.Value, kept);
        if (outcome == SandboxRelease.NotVisible)
            return Refuse(runId, ReleaseFailureKind.HostRefused, NotVisibleDetail(kept.Name));
        await store.ClearAsync(runId, kept.Name, ct);
        logger.LogInformation("Run {RunId} kept sandbox {Sandbox} released: {Outcome}", runId, kept.Name, outcome);
        return new ReleasedSandbox(kept.Name, outcome);
    }

    // GitHub answers 404 both for a deleted Codespace and for one owned by another account, so only
    // the recorded expiry can tell them apart: past it, the worker's sweep deleted it on schedule.
    private SandboxRelease SettleNotVisible(SandboxRelease outcome, KeptSandbox kept) =>
        outcome == SandboxRelease.NotVisible && clock.GetUtcNow() >= kept.ExpiresAt ? SandboxRelease.AlreadyGone : outcome;

    private static string NotVisibleDetail(string name) =>
        $"Codespace {name} was not found for the orchestrator token's account: it is either already gone, " +
        "or the token belongs to a different account than the one that created it. The record is kept until the token is checked";

    private Result<ReleasedSandbox, ReleaseFailure> Refuse(Guid runId, ReleaseFailureKind kind, string detail)
    {
        logger.LogWarning("Release of run {RunId} kept sandbox refused ({Kind}): {Detail}", runId, kind, detail);
        return new ReleaseFailure(kind, detail);
    }
}
