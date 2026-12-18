using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Exceptions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class RewindRunHandlerTests
{
    private readonly InMemoryRuns _runs = new();
    private readonly InMemoryRunControl _control;
    private readonly InMemoryTaskQueue _queue = new();
    private readonly RecordingFiringStarts _starts = new();
    private readonly Guid _pinId = Guid.NewGuid();
    private readonly Guid _sourceClaim = Guid.NewGuid();
    private readonly Run _source;
    private readonly FactoryTask _task;
    private readonly RunStep _step;

    public RewindRunHandlerTests()
    {
        _control = new InMemoryRunControl(_runs);
        _source = _runs.AddRun(RunStatus.Running, pinId: _pinId);
        _source.ClaimId = _sourceClaim;
        _task = new FactoryTask { Id = _source.TaskId, Status = FactoryTaskStatus.Running, ClaimId = _sourceClaim };
        _queue.Put(_task.Id, FactoryTaskStatus.Running, _sourceClaim);
        _step = _runs.AddStepAsync(new RunStep { RunId = _source.Id, NodeName = "coder", CommitSha = "abc123" }).Result;
    }

    private RewindRunHandler Sut() => new(_runs, RepositoryStubs.TasksById(_task), _control, _queue.Queue, _starts,
        NullLogger<RewindRunHandler>.Instance);

    private ValueTask<RewindResult> Rewind(string startNode = "coder") =>
        Sut().Handle(new RewindRunCommand(_source.Id, _step.Id, startNode), default);

    [Fact]
    public async Task Rewinding_an_open_run_queues_a_run_on_the_same_pin_that_resumes_at_the_chosen_node()
    {
        var result = await Rewind("reviewer");

        var rewound = _runs.Runs[result.NewRunId];
        Assert.Equal((RunStatus.Queued, _pinId, "hash-" + _pinId), (rewound.Status, rewound.PinId, rewound.PinContentHash));
        Assert.Equal((_source.Id, "abc123", "reviewer"), (rewound.RewoundFromRunId, rewound.RewindToSha, rewound.StartNode));
    }

    [Fact]
    public async Task The_open_source_is_cancelled_as_superseded_and_its_task_stays_with_the_rewind()
    {
        var result = await Rewind();

        Assert.Equal(SourceSupersession.Superseded, result.Source);
        Assert.Equal(RunStatus.Cancelled, _source.Status);
        Assert.Equal("superseded by rewind", _control.CancelReasons[_source.Id]);
        var rewound = _runs.Runs[result.NewRunId];
        Assert.Equal(new TaskClaimState(FactoryTaskStatus.Running, rewound.ClaimId), _queue.States[_task.Id]);
        Assert.NotEqual(_sourceClaim, rewound.ClaimId);
    }

    [Fact]
    public async Task An_ended_source_is_not_cancelled_and_its_finished_task_is_re_entered()
    {
        _source.Status = RunStatus.Failed;
        _task.Status = FactoryTaskStatus.Failed;
        _queue.Put(_task.Id, FactoryTaskStatus.Failed, null);

        var result = await Rewind();

        Assert.Equal(SourceSupersession.NotRunning, result.Source);
        Assert.Equal(RunStatus.Failed, _source.Status);
        Assert.Equal(FactoryTaskStatus.Running, _queue.States[_task.Id].Status);
    }

    [Fact]
    public async Task A_queue_write_that_fails_gives_the_task_back_and_leaves_the_source_running()
    {
        _control.StartFailure = new InvalidOperationException("db down");

        await Assert.ThrowsAsync<InvalidOperationException>(async () => await Rewind());

        Assert.Equal(RunStatus.Running, _source.Status);
        Assert.Equal(new TaskClaimState(FactoryTaskStatus.Running, _sourceClaim), _queue.States[_task.Id]);
    }

    [Fact]
    public async Task A_task_another_claim_holds_refuses_the_rewind_and_starts_nothing()
    {
        _queue.Put(_task.Id, FactoryTaskStatus.Running, Guid.NewGuid());

        await Assert.ThrowsAsync<RewindTaskNotOwnedException>(async () => await Rewind());

        Assert.Single(_runs.Runs);
    }

    [Fact]
    public async Task A_run_cut_before_pins_existed_cannot_be_rewound()
    {
        _source.PinId = null;

        await Assert.ThrowsAsync<InvalidOperationException>(async () => await Rewind());

        Assert.Equal(RunStatus.Running, _source.Status);
    }

    [Fact]
    public async Task A_step_of_another_run_is_refused()
    {
        var foreign = await _runs.AddStepAsync(new RunStep { RunId = Guid.NewGuid(), CommitSha = "def" });

        await Assert.ThrowsAsync<RewindStepNotOfRunException>(async () =>
            await Sut().Handle(new RewindRunCommand(_source.Id, foreign.Id, "coder"), default));
    }

    [Fact]
    public async Task A_step_without_a_commit_is_refused()
    {
        var bare = await _runs.AddStepAsync(new RunStep { RunId = _source.Id, NodeName = "gate" });

        await Assert.ThrowsAsync<InvalidOperationException>(async () =>
            await Sut().Handle(new RewindRunCommand(_source.Id, bare.Id, "coder"), default));
    }

    [Fact]
    public async Task A_task_owned_by_a_trigger_firing_is_refused()
    {
        _task.TriggerFiringId = Guid.NewGuid();

        await Assert.ThrowsAsync<TriggerFiringTaskRerunException>(async () => await Rewind());
    }

    [Fact]
    public async Task A_blank_start_node_is_refused()
    {
        await Assert.ThrowsAsync<ArgumentException>(async () => await Rewind(" "));
    }
}
