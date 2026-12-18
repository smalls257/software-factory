using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class TriggerAdministrationTests
{
    private readonly InMemoryTriggerRepository _triggers = new();
    private readonly InMemoryFiringRepository _firings = new();
    private readonly InMemoryProjects _projects = new();
    private readonly StubLoopRegistry _registry = new(new LoopVersionInfo("sf-acceptance", 4, [new DeclaredParam("sha", true)]));

    private TriggerDraftValidator Validator => new(_projects, _registry);
    private CreateTriggerHandler Create => new(_triggers, Validator);

    private static TriggerDraft Draft(string loopRef = "sf-acceptance@4", string repo = "me/app") => new(
        "on-merge", loopRef, repo,
        new Dictionary<string, TriggerBinding> { ["sha"] = new TriggerBinding.FromEvent("commit_sha") },
        new FiringSpec.BranchMerge("main"), TriggerApproval.BeforeStart, TriggerConcurrency.Serialize);

    [Fact]
    public async Task ValidDraft_CreatesAnActiveTrigger()
    {
        var result = await Create.HandleAsync(_projects.Project.Id, Draft(), default);
        Assert.Equal(TriggerState.Active, result.Value.State);
        Assert.Single(_triggers.Rows);
    }

    [Fact]
    public async Task LatestBinding_IsAcceptedAndStoredAsGiven()
    {
        var result = await Create.HandleAsync(_projects.Project.Id, Draft("sf-acceptance@latest"), default);
        Assert.Equal("sf-acceptance@latest", result.Value.LoopRef);
    }

    [Fact]
    public async Task LatestBinding_IsValidatedAgainstTheNewestVersionsParams()
    {
        var draft = Draft("sf-acceptance@latest") with { Bindings = new Dictionary<string, TriggerBinding>() };
        var result = await Create.HandleAsync(_projects.Project.Id, draft, default);
        Assert.Equal(TriggerError.BindingInvalid, result.Error.Code);
    }

    [Fact]
    public async Task PatchingToLatest_IsAccepted()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        var result = await new UpdateTriggerHandler(_triggers, Validator)
            .HandleAsync(created.Id, new TriggerPatch { LoopRef = "sf-acceptance@latest" }, default);
        Assert.Equal("sf-acceptance@latest", result.Value.LoopRef);
    }

    [Theory]
    [InlineData("sf-acceptance", TriggerError.LoopRefNotExact)]
    [InlineData("sf-acceptance@nope", TriggerError.LoopRefNotExact)]
    [InlineData("ghost@latest", TriggerError.LoopVersionNotFound)]
    [InlineData("sf-acceptance@9", TriggerError.LoopVersionNotFound)]
    public async Task UnusableLoopRef_IsRefusedByName(string loopRef, TriggerError expected)
    {
        var result = await Create.HandleAsync(_projects.Project.Id, Draft(loopRef), default);
        Assert.Equal(expected, result.Error.Code);
        Assert.Empty(_triggers.Rows);
    }

    // context-service accepts dict-shaped params; the Trigger tier cannot validate bindings
    // against them, so it refuses the version by name instead of answering 500.
    [Fact]
    public async Task LoopVersionWithUnsupportedParams_IsRefusedByName()
    {
        _registry.Throws = new UnsupportedLoopVersionException("sf-acceptance@4", "params is an Object, not a list");
        var result = await Create.HandleAsync(_projects.Project.Id, Draft(), default);
        Assert.Equal(TriggerError.LoopVersionUnsupported, result.Error.Code);
        Assert.Contains("sf-acceptance@4", result.Error.Detail);
        Assert.Empty(_triggers.Rows);
    }

    [Fact]
    public async Task RepoNotRegisteredOnTheProject_IsRefused()
    {
        var result = await Create.HandleAsync(_projects.Project.Id, Draft(repo: "someone/else"), default);
        Assert.Equal(TriggerError.RepoNotRegistered, result.Error.Code);
    }

    [Fact]
    public async Task DuplicateName_IsNameTaken()
    {
        await Create.HandleAsync(_projects.Project.Id, Draft(), default);
        var second = await Create.HandleAsync(_projects.Project.Id, Draft(), default);
        Assert.Equal(TriggerError.NameTaken, second.Error.Code);
    }

    [Fact]
    public async Task Update_RevalidatesAgainstTheNewLoopVersion()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        var update = new UpdateTriggerHandler(_triggers, Validator);
        var result = await update.HandleAsync(created.Id, new TriggerPatch { Bindings = new Dictionary<string, TriggerBinding>() }, default);
        Assert.Equal(TriggerError.BindingInvalid, result.Error.Code);
    }

    [Fact]
    public async Task Update_WithOneField_KeepsEveryOtherField()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        var update = new UpdateTriggerHandler(_triggers, Validator);
        var result = await update.HandleAsync(created.Id, new TriggerPatch { Concurrency = TriggerConcurrency.AllowParallel }, default);
        Assert.Equal(TriggerConcurrency.AllowParallel, result.Value.Concurrency);
        Assert.Equal(created with { Concurrency = TriggerConcurrency.AllowParallel, UpdatedAt = result.Value.UpdatedAt }, result.Value);
    }

    // m5: nothing to change, so nothing is written -- the stored Trigger comes back as is.
    [Fact]
    public async Task Update_WithNoFields_ReturnsTheStoredTriggerWithoutWriting()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        var refusingWrites = new WriteRacingTriggers(_triggers, _ => throw new InvalidOperationException("an empty PATCH must not write"));
        var result = await new UpdateTriggerHandler(refusingWrites, Validator).HandleAsync(created.Id, new TriggerPatch(), default);
        Assert.Equal(created, result.Value);
    }

    [Fact]
    public async Task Update_ThatRenames_IsRefused()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        var result = await new UpdateTriggerHandler(_triggers, Validator).HandleAsync(created.Id, new TriggerPatch { Name = "renamed" }, default);
        Assert.Equal(TriggerError.RenameNotSupported, result.Error.Code);
        Assert.Equal("on-merge", _triggers.Rows[created.Id].Name);
    }

    [Fact]
    public async Task Update_ReturnsTheStoredTrigger_IncludingAPauseThatLandedMeanwhile()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        var racing = new WriteRacingTriggers(_triggers, id => _triggers.SetStateAsync(id, TriggerState.Paused));
        var result = await new UpdateTriggerHandler(racing, Validator).HandleAsync(created.Id, new TriggerPatch { Concurrency = TriggerConcurrency.AllowParallel }, default);
        Assert.Equal(TriggerState.Paused, result.Value.State);
    }

    [Fact]
    public async Task Update_OfATriggerDeletedMeanwhile_IsNotFound()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        var racing = new WriteRacingTriggers(_triggers, id => _triggers.DeleteAsync(id));
        var result = await new UpdateTriggerHandler(racing, Validator).HandleAsync(created.Id, new TriggerPatch { Concurrency = TriggerConcurrency.AllowParallel }, default);
        Assert.Equal(TriggerError.TriggerNotFound, result.Error.Code);
    }

    // m4: two PATCHes of different fields built from the same read. The second must not write
    // its stale copy of the first's field back -- it is refused as a conflict instead.
    [Fact]
    public async Task Update_BuiltFromAReadAnotherUpdateOvertook_IsAConflictAndRevertsNothing()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        var other = new UpdateTriggerHandler(_triggers, Validator);
        var racing = new WriteRacingTriggers(_triggers, id => other.HandleAsync(id, new TriggerPatch { Concurrency = TriggerConcurrency.AllowParallel }, default));

        var result = await new UpdateTriggerHandler(racing, Validator).HandleAsync(created.Id, new TriggerPatch { Approval = TriggerApproval.BeforeStart }, default);

        Assert.Equal(TriggerError.ConcurrentModification, result.Error.Code);
        Assert.Equal(TriggerConcurrency.AllowParallel, _triggers.Rows[created.Id].Concurrency);
        Assert.Equal(created.Approval, _triggers.Rows[created.Id].Approval);
    }

    // Lands a concurrent write between the handler's read and its update.
    private sealed class WriteRacingTriggers(InMemoryTriggerRepository inner, Func<Guid, Task> concurrentWrite) : ITriggerRepository
    {
        public Task<CSharpFunctionalExtensions.Maybe<Trigger>> GetAsync(Guid id, CancellationToken ct = default) => inner.GetAsync(id, ct);
        public Task<IReadOnlyList<Trigger>> ListForProjectAsync(Guid projectId, CancellationToken ct = default) => inner.ListForProjectAsync(projectId, ct);
        public Task<IReadOnlyList<Trigger>> ListByEventKindAsync(string eventKind, CancellationToken ct = default) => inner.ListByEventKindAsync(eventKind, ct);
        public Task<bool> TryInsertAsync(Trigger trigger, CancellationToken ct = default) => inner.TryInsertAsync(trigger, ct);
        public async Task<bool> UpdateAsync(Trigger expected, Trigger updated, CancellationToken ct = default)
        {
            await concurrentWrite(updated.Id);
            return await inner.UpdateAsync(expected, updated, ct);
        }
        public Task SetStateAsync(Guid id, TriggerState state, CancellationToken ct = default) => inner.SetStateAsync(id, state, ct);
        public Task DeleteAsync(Guid id, CancellationToken ct = default) => inner.DeleteAsync(id, ct);
    }

    [Fact]
    public async Task Pause_ChangesOnlyTheState()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        var paused = await new ChangeTriggerStateHandler(_triggers).HandleAsync(created.Id, TriggerState.Paused, default);
        Assert.Equal(TriggerState.Paused, paused.Value.State);
        Assert.Equal(created.LoopRef, paused.Value.LoopRef);
    }

    [Fact]
    public async Task Delete_WhileWorkIsUnfinished_IsBusy()
    {
        var created = (await Create.HandleAsync(_projects.Project.Id, Draft(), default)).Value;
        _firings.UnfinishedWork = true;
        var result = await new DeleteTriggerHandler(_triggers, _firings).HandleAsync(created.Id, default);
        Assert.Equal(TriggerError.TriggerBusy, result.Error.Code);
        Assert.Single(_triggers.Rows);
    }
}
