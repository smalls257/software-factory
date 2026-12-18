using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class RunQueryHandlerTests
{
    private readonly InMemoryRuns _runs = new();

    [Fact]
    public async Task GetRun_returns_the_persisted_status_as_stored()
    {
        var run = _runs.AddRun(RunStatus.WaitingGate);

        var found = await new GetRunHandler(_runs).Handle(new GetRunQuery(run.Id), default);

        Assert.Equal(RunStatus.WaitingGate, found!.Status);
    }

    [Fact]
    public async Task GetRun_is_null_for_an_unknown_run()
    {
        Assert.Null(await new GetRunHandler(_runs).Handle(new GetRunQuery(Guid.NewGuid()), default));
    }

    [Fact]
    public async Task GetRunTree_returns_the_stored_tree_with_each_nodes_persisted_status()
    {
        var root = _runs.AddRun(RunStatus.Running);
        var child = _runs.AddRun(RunStatus.Completed);
        _runs.Tree = new RunTreeNode(root, [new RunTreeNode(child, [])]);

        var tree = await new GetRunTreeHandler(_runs).Handle(new GetRunTreeQuery(root.Id), default);

        Assert.Equal([RunStatus.Running, RunStatus.Completed], new[] { tree!.Run.Status, tree.Children.Single().Run.Status });
    }

    [Fact]
    public async Task ListRuns_filters_by_status_and_reports_the_total_before_paging()
    {
        _runs.AddRun(RunStatus.Queued);
        _runs.AddRun(RunStatus.WaitingGate);
        _runs.AddRun(RunStatus.WaitingGate);

        var page = await new ListRunsHandler(_runs).Handle(new ListRunsQuery(Status: RunStatus.WaitingGate, Limit: 1), default);

        Assert.Equal((2, 1), (page.Total, page.Items.Count));
        Assert.Equal(RunStatus.WaitingGate, page.Items.Single().Status);
    }

    [Fact]
    public async Task ListRuns_pages_by_one_based_page_number()
    {
        for (var i = 0; i < 3; i++) _runs.AddRun(RunStatus.Running);

        var page = await new ListRunsHandler(_runs).Handle(new ListRunsQuery(Page: 2, Limit: 2), default);

        Assert.Equal((3, 1, 2), (page.Total, page.Items.Count, page.Page));
    }

    [Fact]
    public async Task ListRuns_filters_by_project_loop_prefix_and_search_across_run_and_task_fields()
    {
        var targetProject = Guid.NewGuid();
        var otherProject = Guid.NewGuid();
        var matchingTask = new FactoryTask
        {
            Id = Guid.NewGuid(),
            ProjectId = targetProject,
            LoopRef = "prod_observer@2",
            Title = "Investigate checkout latency",
            Description = "p99 regression on payment gateway",
            SourceBranch = "agent/latency-fix",
        };
        var wrongLoopTask = new FactoryTask
        {
            Id = Guid.NewGuid(),
            ProjectId = targetProject,
            LoopRef = "sf-acceptance@4",
            Title = "Investigate checkout latency",
        };
        var wrongProjectTask = new FactoryTask
        {
            Id = Guid.NewGuid(),
            ProjectId = otherProject,
            LoopRef = "prod_observer@2",
            Title = "Investigate checkout latency",
        };
        _runs.Tasks[matchingTask.Id] = matchingTask;
        _runs.Tasks[wrongLoopTask.Id] = wrongLoopTask;
        _runs.Tasks[wrongProjectTask.Id] = wrongProjectTask;

        var expectedRun = _runs.AddRun(RunStatus.Failed, taskId: matchingTask.Id);
        expectedRun.FailureReason = """{"kind":"unrouted","node_id":"observe"}""";
        _runs.AddRun(RunStatus.Failed, taskId: wrongLoopTask.Id);
        _runs.AddRun(RunStatus.Failed, taskId: wrongProjectTask.Id);

        var byPrefixAndSearch = await new ListRunsHandler(_runs).Handle(
            new ListRunsQuery(ProjectId: targetProject, LoopRef: "prod_observer", Search: "unrouted"), default);
        var byExactLoopAndBranch = await new ListRunsHandler(_runs).Handle(
            new ListRunsQuery(ProjectId: targetProject, LoopRef: "prod_observer@2", Search: "latency-fix"), default);

        Assert.Equal(expectedRun.Id, Assert.Single(byPrefixAndSearch.Items).Id);
        Assert.Equal(expectedRun.Id, Assert.Single(byExactLoopAndBranch.Items).Id);
    }

    [Fact]
    public async Task ListRuns_clamps_page_and_limit_within_safe_bounds()
    {
        _runs.AddRun(RunStatus.Completed);

        var clamped = await new ListRunsHandler(_runs).Handle(new ListRunsQuery(Page: 0, Limit: 999), default);

        Assert.Equal((1, ListRunsHandler.MaxPageLimit, 1), (clamped.Page, clamped.Limit, clamped.Items.Count));
    }
}
