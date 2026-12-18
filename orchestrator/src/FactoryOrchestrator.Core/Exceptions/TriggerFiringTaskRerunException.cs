using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Exceptions;

// A Trigger firing's task runs only through its Trigger: the firing records one run and its
// Trigger's runtime slot tracks it, so any run started by hand -- a requeue, a submission naming the
// task, a rewind, a retry from escalation -- would happen behind the firing. Not an
// InvalidOperationException: callers map that to 400, and this is a 409 the operator resolves by
// re-firing the Trigger.
public sealed class TriggerFiringTaskRerunException(Guid taskId) : Exception(MessageFor(taskId))
{
    public static string MessageFor(Guid taskId) =>
        $"task {taskId} is a Trigger firing's run and cannot be re-run by hand; re-fire the Trigger instead";

    public static void ThrowIfFiringOwned(FactoryTask task)
    {
        if (task.TriggerFiringId is not null)
            throw new TriggerFiringTaskRerunException(task.Id);
    }
}
