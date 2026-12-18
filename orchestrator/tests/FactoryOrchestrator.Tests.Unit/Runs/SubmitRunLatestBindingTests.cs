using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Unit.Attachments;

namespace FactoryOrchestrator.Tests.Unit.Runs;

// A name@latest binding is resolved once, when the run is created, so the task, the pin cut
// and the run all record an exact ref and context-service never sees "latest".
public class SubmitRunLatestBindingTests
{
    private readonly StubLoopRegistry _registry = new(
        new LoopVersionInfo("build", 5, []), new LoopVersionInfo("build", 6, []));
    private readonly InMemoryRuns _runs = new();
    private readonly InMemorySubmittedTasks _tasks = new();
    private readonly KnownLoopsPinResolver _pins = new();
    private readonly Project _project = new() { Id = Guid.NewGuid(), Name = "acme" };

    private SubmitRunHandler Sut => SubmitRunHandlerFactory.Create(
        RepositoryStubs.ProjectsByName(_project), _tasks, _pins, new InMemoryRunControl(_runs), _runs, _registry);

    private static SubmitRunRequest Request(string? loop) => new("acme", null, "ship it", "org/repo", loop);

    [Fact]
    public async Task Latest_is_resolved_to_the_newest_exact_ref_on_the_task_and_the_pin_cut()
    {
        var pin = _pins.Teach("build@6");

        var result = await Sut.HandleAsync(Request("build@latest"), CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal("build@6", Assert.Single(_tasks.Committed).Task.LoopRef);
        Assert.Equal("build@6", Assert.Single(_pins.Cuts).Loop);
        Assert.Equal(pin.PinId, _runs.Runs[result.Value.RunId].PinId);
    }

    [Fact]
    public async Task A_project_default_of_latest_resolves_the_same_way()
    {
        _project.DefaultLoopRef = "build@latest";
        _pins.Teach("build@6");

        var result = await Sut.HandleAsync(Request(null), CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal("build@6", Assert.Single(_pins.Cuts).Loop);
    }

    [Fact]
    public async Task A_pinned_ref_stays_on_its_version_though_a_newer_one_exists()
    {
        _pins.Teach("build@5");

        var result = await Sut.HandleAsync(Request("build@5"), CancellationToken.None);

        Assert.True(result.IsSuccess);
        Assert.Equal("build@5", Assert.Single(_tasks.Committed).Task.LoopRef);
        Assert.Equal(0, _registry.Calls);
    }

    [Fact]
    public async Task A_loop_with_no_published_version_is_refused_by_name_before_any_task_is_written()
    {
        var result = await Sut.HandleAsync(Request("ghost@latest"), CancellationToken.None);

        Assert.Equal(SubmitRunError.LoopHasNoPublishedVersion, result.Error.Kind);
        Assert.Empty(_tasks.Committed);
        Assert.Empty(_pins.Cuts);
    }

    [Fact]
    public async Task An_unreachable_registry_is_the_transient_pin_store_outage_not_a_fallback_to_a_version()
    {
        _registry.Unreachable = true;

        var result = await Sut.HandleAsync(Request("build@latest"), CancellationToken.None);

        Assert.Equal(SubmitRunError.PinStoreUnavailable, result.Error.Kind);
        Assert.Empty(_tasks.Committed);
        Assert.Empty(_pins.Cuts);
    }

    [Fact]
    public async Task A_repeat_of_an_identified_latest_submission_reports_the_run_without_resolving_again()
    {
        _pins.Teach("build@6");
        var identity = new SubmissionIdentity(Guid.NewGuid(), Guid.NewGuid());

        var first = await Sut.HandleAsync(Request("build@latest"), identity, CancellationToken.None);
        var repeat = await Sut.HandleAsync(Request("build@latest"), identity, CancellationToken.None);

        // A repeat reports the run the first attempt started; it does not re-derive placement.
        Assert.Equal(first.Value with { Placement = null }, repeat.Value);
        Assert.NotNull(first.Value.Placement);
        Assert.Null(repeat.Value.Placement);
        Assert.Equal(1, _registry.Calls);
    }
}
