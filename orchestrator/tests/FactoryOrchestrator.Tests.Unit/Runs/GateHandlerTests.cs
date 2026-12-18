using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class GateHandlerTests
{
    private readonly InMemoryRuns _runs = new();
    private readonly InMemoryRunControl _control;
    private readonly InMemoryAttention _attention = new();

    public GateHandlerTests() => _control = new InMemoryRunControl(_runs);

    private Run WaitingRunWithPrompt()
    {
        var run = _runs.AddRun(RunStatus.WaitingGate);
        _attention.Items.Add(new AttentionItem { Id = Guid.NewGuid(), RunId = run.Id, EventType = "gate_waiting" });
        return run;
    }

    [Fact]
    public async Task Approving_a_waiting_run_queues_it_with_the_decision_and_closes_the_operators_prompt()
    {
        var run = WaitingRunWithPrompt();

        var result = await new ApproveGateHandler(_control, _attention).Handle(new ApproveGateCommand(run.Id, "lgtm", "ana"), default);

        Assert.True(result.IsSuccess);
        Assert.Equal(RunStatus.Queued, run.Status);
        Assert.Equal(new GateVerdict(true, "lgtm", "ana"), _control.Verdicts[run.Id]);
        Assert.True(_attention.Items.Single().Resolved);
        Assert.Equal("ana", _attention.Items.Single().ResolvedBy);
    }

    [Fact]
    public async Task Rejecting_a_waiting_run_records_the_reason_and_closes_the_prompt()
    {
        var run = WaitingRunWithPrompt();

        var result = await new RejectGateHandler(_control, _attention).Handle(new RejectGateCommand(run.Id, "wrong approach"), default);

        Assert.True(result.IsSuccess);
        Assert.Equal(new GateVerdict(false, "wrong approach", "operator"), _control.Verdicts[run.Id]);
        Assert.True(_attention.Items.Single().Resolved);
    }

    [Theory]
    [InlineData(RunStatus.Running, RunControlFailureKind.NotWaitingForGate)]
    [InlineData(RunStatus.Queued, RunControlFailureKind.NotWaitingForGate)]
    [InlineData(RunStatus.Completed, RunControlFailureKind.AlreadyEnded)]
    public async Task A_run_not_at_a_gate_refuses_the_answer_and_leaves_the_prompt_standing(RunStatus status, RunControlFailureKind expected)
    {
        var run = _runs.AddRun(status);
        _attention.Items.Add(new AttentionItem { Id = Guid.NewGuid(), RunId = run.Id, EventType = "gate_waiting" });

        var result = await new ApproveGateHandler(_control, _attention).Handle(new ApproveGateCommand(run.Id), default);

        Assert.Equal(expected, result.Error.Kind);
        Assert.Equal(status, run.Status);
        Assert.False(_attention.Items.Single().Resolved);
    }

    [Fact]
    public async Task An_unknown_run_is_a_RunNotFound_failure()
    {
        var result = await new RejectGateHandler(_control, _attention).Handle(new RejectGateCommand(Guid.NewGuid()), default);

        Assert.Equal(RunControlFailureKind.RunNotFound, result.Error.Kind);
    }
}
