using FactoryOrchestrator.Application.Webhooks;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Unit.Runs;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Webhooks;

public class HandlePrClosedHandlerTests
{
    private const string PrUrl = "https://github.com/org/repo/pull/42";
    private readonly InMemoryRuns _runs = new();
    private readonly InMemoryRunControl _control;
    private readonly InMemoryAttention _attention = new();
    private readonly HandlePrClosedHandler _sut;

    public HandlePrClosedHandlerTests()
    {
        _control = new InMemoryRunControl(_runs);
        var mediator = new RunCommandMediator(_runs, _control, _attention);
        _sut = new HandlePrClosedHandler(_runs, mediator, NullLogger<HandlePrClosedHandler>.Instance);
    }

    [Fact]
    public async Task Non_agent_branch_leaves_the_run_alone()
    {
        var run = _runs.AddRun(RunStatus.Running, prUrl: PrUrl);

        await _sut.Handle(new HandlePrClosedCommand(PrUrl, "feature/fix", PrClosure.ClosedUnmerged), default);

        Assert.Equal(RunStatus.Running, run.Status);
    }

    [Fact]
    public async Task Unmerged_close_cancels_an_open_run()
    {
        var run = _runs.AddRun(RunStatus.Running, prUrl: PrUrl);

        await _sut.Handle(new HandlePrClosedCommand(PrUrl, "agent/abc/slug", PrClosure.ClosedUnmerged), default);

        Assert.Equal(RunStatus.Cancelled, run.Status);
    }

    [Fact]
    public async Task Unmerged_close_leaves_an_already_ended_run_with_its_recorded_end()
    {
        var run = _runs.AddRun(RunStatus.Completed, prUrl: PrUrl);

        await _sut.Handle(new HandlePrClosedCommand(PrUrl, "agent/abc/slug", PrClosure.ClosedUnmerged), default);

        Assert.Equal(RunStatus.Completed, run.Status);
    }

    [Fact]
    public async Task Merged_pr_approves_the_gate_and_resolves_the_attention_item_for_a_waiting_run()
    {
        var run = _runs.AddRun(RunStatus.WaitingGate, prUrl: PrUrl);
        _runs.Cycles[run.Id] = [PausedCycle.With(run.Id, PausedCycle.AsksForTheMerge)];
        _attention.Items.Add(new AttentionItem { Id = Guid.NewGuid(), RunId = run.Id, EventType = "gate_waiting" });

        await _sut.Handle(new HandlePrClosedCommand(PrUrl, "agent/abc/slug", PrClosure.Merged), default);

        Assert.Equal(RunStatus.Queued, run.Status);
        Assert.Equal(new GateVerdict(true, "PR merged", "github"), _control.Verdicts[run.Id]);
        Assert.True(_attention.Items.Single().Resolved);
    }

    [Fact]
    public async Task Merged_pr_is_a_no_op_when_the_run_is_not_at_a_gate()
    {
        var run = _runs.AddRun(RunStatus.Running, prUrl: PrUrl);

        await _sut.Handle(new HandlePrClosedCommand(PrUrl, "agent/abc/slug", PrClosure.Merged), default);

        Assert.Equal(RunStatus.Running, run.Status);
        Assert.Empty(_control.Verdicts);
    }

    [Fact]
    public async Task A_merge_does_not_approve_the_deploy_that_follows_it()
    {
        var run = _runs.AddRun(RunStatus.WaitingGate, prUrl: PrUrl);
        _runs.Cycles[run.Id] = [PausedCycle.With(run.Id, PausedCycle.AsksToDeploy)];

        await _sut.Handle(new HandlePrClosedCommand(PrUrl, "agent/abc/slug", PrClosure.Merged), default);

        Assert.Equal(RunStatus.WaitingGate, run.Status);
        Assert.Empty(_control.Verdicts);
    }
}
