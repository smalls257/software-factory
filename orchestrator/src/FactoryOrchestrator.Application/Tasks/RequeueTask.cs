using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Tasks;

// Why a requeue did not happen decides the answer: a task outside the re-runnable set (e.g.
// Completed) is a plain conflict, while a Trigger firing's task is re-run only by re-firing its
// Trigger -- the operator needs to be told which, not handed a fake 204 or a vague 409.
public enum TaskRequeueOutcome { Requeued, NotRerunnable, OwnedByTriggerFiring }

public record RequeueTaskCommand(Guid Id, RerunStart StartFrom = RerunStart.Main) : ICommand<TaskRequeueOutcome>;

public sealed class RequeueTaskHandler(
    ITaskQueue queue,
    ITaskRepository tasks,
    ITaskCancelCascade cascade) : ICommandHandler<RequeueTaskCommand, TaskRequeueOutcome>
{
    public async ValueTask<TaskRequeueOutcome> Handle(RequeueTaskCommand command, CancellationToken ct)
    {
        var refusal = RequeueRefusal.For(await tasks.GetByIdAsync(command.Id, ct));
        if (refusal is { } refused)
            return refused;
        await cascade.CancelOpenRunsAsync(command.Id, ct);
        return await queue.RequeueAsync(command.Id, command.StartFrom, ct) > 0
            ? TaskRequeueOutcome.Requeued
            : TaskRequeueOutcome.NotRerunnable;
    }
}

// Decided before any run is cancelled: a refused requeue must leave a live run alone. The queue
// repeats both guards in its UPDATE, so a task that changes between this read and that write
// is still not requeued -- it only costs the cancelled run, which the requeue replaces.
internal static class RequeueRefusal
{
    private static readonly FactoryTaskStatus[] Rerunnable =
        [FactoryTaskStatus.Running, FactoryTaskStatus.Failed, FactoryTaskStatus.Cancelled];

    public static TaskRequeueOutcome? For(Maybe<FactoryTask> task)
    {
        if (task.HasNoValue)
            return TaskRequeueOutcome.NotRerunnable;
        if (task.Value.TriggerFiringId is not null)
            return TaskRequeueOutcome.OwnedByTriggerFiring;
        return Rerunnable.Contains(task.Value.Status) ? null : TaskRequeueOutcome.NotRerunnable;
    }
}
