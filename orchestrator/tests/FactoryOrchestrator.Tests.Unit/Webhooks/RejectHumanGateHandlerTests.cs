using FactoryOrchestrator.Application.Webhooks;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Unit.Runs;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Webhooks;

public class RejectHumanGateHandlerTests
{
    private readonly InMemoryRuns _runs = new();
    private readonly InMemoryRunControl _control;
    private readonly InMemoryAttention _attention = new();
    private readonly RejectHumanGateHandler _sut;

    public RejectHumanGateHandlerTests()
    {
        _control = new InMemoryRunControl(_runs);
        var mediator = new RunCommandMediator(_runs, _control, _attention);
        _sut = new RejectHumanGateHandler(_runs, mediator, NullLogger<RejectHumanGateHandler>.Instance);
    }

    [Fact]
    public async Task Review_feedback_rejects_the_waiting_gate_run_for_the_branchs_task()
    {
        var taskId = Guid.NewGuid();
        var run = _runs.AddRun(RunStatus.WaitingGate, taskId: taskId);
        _attention.Items.Add(new AttentionItem { Id = Guid.NewGuid(), RunId = run.Id, EventType = "gate_waiting" });

        await _sut.Handle(new RejectHumanGateCommand($"agent/{taskId}/fix", "fix tests"), default);

        Assert.Equal(RunStatus.Queued, run.Status);
        Assert.Equal(new GateVerdict(false, "fix tests", "github"), _control.Verdicts[run.Id]);
        Assert.True(_attention.Items.Single().Resolved);
    }

    [Fact]
    public async Task Review_feedback_ignores_runs_that_are_not_waiting_at_a_gate()
    {
        var taskId = Guid.NewGuid();
        var run = _runs.AddRun(RunStatus.Running, taskId: taskId);

        await _sut.Handle(new RejectHumanGateCommand($"agent/{taskId}/fix", "fix tests"), default);

        Assert.Equal(RunStatus.Running, run.Status);
        Assert.Empty(_control.Verdicts);
    }

    [Theory]
    [InlineData("agent/11111111-1111-1111-1111-111111111111/my-slug", "11111111-1111-1111-1111-111111111111")]
    [InlineData("agent/11111111-1111-1111-1111-111111111111-my-slug", "11111111-1111-1111-1111-111111111111")]
    [InlineData("feature/no-id", null)]
    [InlineData("main", null)]
    public void ParseTaskIdFromBranch_supports_both_branch_formats(string branch, string? expected)
    {
        var parsed = RejectHumanGateHandler.ParseTaskIdFromBranch(branch);

        Assert.Equal(expected is null ? null : Guid.Parse(expected), parsed);
    }
}
