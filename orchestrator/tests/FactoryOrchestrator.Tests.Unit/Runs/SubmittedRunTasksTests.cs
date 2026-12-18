using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class SubmittedRunTasksTests
{
    private readonly Dictionary<Guid, FactoryTask> _tasks = [];
    private readonly Project _project = new()
    {
        Id = Guid.NewGuid(),
        Name = "acme",
        Repos = [new ProjectRepo { Repo = "org/repo", RepoUrl = "https://github.com/org/repo.git" }],
    };

    private SubmittedRunTasks CreateSut(bool failBeginWithThrow = false, bool refuseConcurrentBegin = false)
    {
        var projects = MethodStub.Of<IProjectRepository>(
            ("GetByIdAsync", (Guid id, CancellationToken ct) => id == _project.Id ? Maybe.From(_project) : Maybe<Project>.None));
        var taskRepo = MethodStub.Of<ITaskRepository>(
            ("GetByIdAsync", (Guid id, CancellationToken ct) => _tasks.TryGetValue(id, out var t) ? Maybe.From(t) : Maybe<FactoryTask>.None));
        var taskClaim = MethodStub.Of<ITaskClaim>(
            ("TryCreateAsync", (FactoryTask t, CancellationToken ct) => _tasks.TryAdd(t.Id, t)));
        var queue = MethodStub.Of<ITaskQueue>(
            ("BeginSubmittedRunAsync", (Guid id, FactoryTaskStatus expected, Guid sub, CancellationToken ct) =>
            {
                if (failBeginWithThrow) throw new InvalidOperationException("db error");
                if (refuseConcurrentBegin) return false;
                if (!_tasks.TryGetValue(id, out var t) || t.Status != expected) return false;
                if (t.Status == FactoryTaskStatus.Running && t.ClaimId != sub) return false;
                t.Status = FactoryTaskStatus.Running;
                t.ClaimId = sub;
                return true;
            }),
            ("ReleaseAsync", (Guid id, FactoryTaskStatus terminal, CancellationToken ct) =>
            {
                if (!_tasks.TryGetValue(id, out var t) || t.Status != FactoryTaskStatus.Running) return false;
                t.Status = terminal;
                t.ClaimId = null;
                return true;
            }),
            ("RestoreAfterUnstartedRunAsync", (Guid id, FactoryTaskStatus prior, Guid sub, CancellationToken ct, DateTime? mark) =>
            {
                if (!_tasks.TryGetValue(id, out var t) || t.Status != FactoryTaskStatus.Running || t.ClaimId != sub) return false;
                t.Status = prior;
                t.ClaimId = null;
                return true;
            }));
        return new SubmittedRunTasks(projects, taskRepo, taskClaim, queue, NullLogger<SubmittedRunTasks>.Instance);
    }

    private static SubmitRunRequest FreshRequest(string loop = "build@1.0.0", string? taskId = null) =>
        new("acme", taskId, taskId is null ? "ship it" : null, "org/repo", loop,
            Params: new Dictionary<string, object?> { ["depth"] = 2 });

    [Fact]
    public async Task Fresh_submission_creates_the_task_Running_with_its_loop_ref_params_and_repo_url()
    {
        var sut = CreateSut();
        var req = FreshRequest();

        var committed = await sut.CommitAsync(req, _project.Id, null, null, default);

        var stored = _tasks[committed.Value.Task.Id];
        Assert.Null(committed.Value.PriorStatus);
        Assert.Equal((FactoryTaskStatus.Running, committed.Value.Submission), (stored.Status, stored.ClaimId));
        Assert.Equal(("build@1.0.0", "https://github.com/org/repo.git"), (stored.LoopRef, stored.RepoUrl));
        Assert.Contains("\"depth\":2", stored.LoopParamsJson);
    }

    [Fact]
    public async Task Releasing_a_fresh_unstarted_task_marks_it_Failed()
    {
        var sut = CreateSut();
        var committed = (await sut.CommitAsync(FreshRequest(), _project.Id, null, null, default)).Value;

        await sut.ReleaseUnstartedAsync(committed, "start failed");

        Assert.Equal((FactoryTaskStatus.Failed, (Guid?)null), (_tasks[committed.Task.Id].Status, _tasks[committed.Task.Id].ClaimId));
    }

    [Theory]
    [InlineData(FactoryTaskStatus.Hold)]
    [InlineData(FactoryTaskStatus.Completed)]
    [InlineData(FactoryTaskStatus.Failed)]
    public async Task Reusing_an_ended_or_held_task_moves_it_to_Running_and_restores_its_prior_status_if_unstarted(FactoryTaskStatus prior)
    {
        var sut = CreateSut();
        var task = new FactoryTask { Id = Guid.NewGuid(), ProjectId = _project.Id, Status = prior };
        _tasks[task.Id] = task;

        var reuse = await sut.FindToReuseAsync(FreshRequest(taskId: task.Id.ToString()), _project.Id, default);
        var committed = (await sut.CommitAsync(FreshRequest(taskId: task.Id.ToString()), _project.Id, reuse.Value, null, default)).Value;
        Assert.Equal(FactoryTaskStatus.Running, task.Status);

        await sut.ReleaseUnstartedAsync(committed, "start failed");
        Assert.Equal((prior, (Guid?)null), (task.Status, task.ClaimId));
    }

    [Theory]
    [InlineData(FactoryTaskStatus.Queued, SubmitRunError.TaskOwnedByScheduler)]
    [InlineData(FactoryTaskStatus.Running, SubmitRunError.TaskAlreadyRunning)]
    public async Task Reusing_a_queued_or_running_task_is_refused(FactoryTaskStatus status, SubmitRunError expected)
    {
        var sut = CreateSut();
        var task = new FactoryTask { Id = Guid.NewGuid(), ProjectId = _project.Id, Status = status };
        _tasks[task.Id] = task;

        var reuse = await sut.FindToReuseAsync(FreshRequest(taskId: task.Id.ToString()), _project.Id, default);

        Assert.Equal(expected, reuse.Error);
    }

    [Fact]
    public async Task Reusing_a_trigger_firings_task_is_refused()
    {
        var sut = CreateSut();
        var task = new FactoryTask
        {
            Id = Guid.NewGuid(), ProjectId = _project.Id, Status = FactoryTaskStatus.Failed, TriggerFiringId = Guid.NewGuid(),
        };
        _tasks[task.Id] = task;

        var reuse = await sut.FindToReuseAsync(FreshRequest(taskId: task.Id.ToString()), _project.Id, default);

        Assert.Equal(SubmitRunError.TaskOwnedByTriggerFiring, reuse.Error);
    }

    [Fact]
    public async Task A_concurrent_status_change_before_begin_returns_TaskStatusChanged()
    {
        var sut = CreateSut(refuseConcurrentBegin: true);
        var task = new FactoryTask { Id = Guid.NewGuid(), ProjectId = _project.Id, Status = FactoryTaskStatus.Completed };
        _tasks[task.Id] = task;

        var committed = await sut.CommitAsync(FreshRequest(taskId: task.Id.ToString()), _project.Id, task, null, default);

        Assert.Equal(SubmitRunError.TaskStatusChanged, committed.Error);
    }

    [Fact]
    public async Task A_repeat_of_an_identified_submission_resumes_its_own_Running_task_and_leaves_it_Running_on_release()
    {
        var sut = CreateSut();
        var identity = new SubmissionIdentity(Guid.NewGuid(), Guid.NewGuid(), Guid.NewGuid());
        await sut.CommitAsync(FreshRequest(), _project.Id, null, identity, default);

        var repeat = (await sut.CommitAsync(FreshRequest(), _project.Id, null, identity, default)).Value;
        await sut.ReleaseUnstartedAsync(repeat, "repeat failed");

        Assert.Equal(FactoryTaskStatus.Running, _tasks[identity.TaskId].Status);
    }

    [Fact]
    public async Task An_identified_submission_whose_task_was_requeued_for_the_scheduler_is_refused()
    {
        var sut = CreateSut();
        var identity = new SubmissionIdentity(Guid.NewGuid(), Guid.NewGuid());
        _tasks[identity.TaskId] = new FactoryTask { Id = identity.TaskId, Status = FactoryTaskStatus.Queued };

        var result = await sut.CommitAsync(FreshRequest(), _project.Id, null, identity, default);

        Assert.Equal(SubmitRunError.TaskOwnedByScheduler, result.Error);
    }

    [Fact]
    public async Task A_task_belonging_to_another_project_is_refused_with_TaskProjectMismatch()
    {
        var sut = CreateSut();
        var task = new FactoryTask { Id = Guid.NewGuid(), ProjectId = Guid.NewGuid(), Status = FactoryTaskStatus.Failed };
        _tasks[task.Id] = task;

        var reuse = await sut.FindToReuseAsync(FreshRequest(taskId: task.Id.ToString()), _project.Id, default);

        Assert.Equal(SubmitRunError.TaskProjectMismatch, reuse.Error);
    }
}
