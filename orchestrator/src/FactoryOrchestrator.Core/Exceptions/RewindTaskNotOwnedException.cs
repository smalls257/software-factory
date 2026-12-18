namespace FactoryOrchestrator.Core.Exceptions;

// A rewind runs only as its task's one attempt: one that cannot take its task -- another run
// holds it Running, or it changed since the rewind read it -- would be a second run beside a
// live one on the same branch. Refused before anything starts; a 409 the operator resolves by
// waiting for (or cancelling) the run that holds the task. Not an InvalidOperationException:
// callers map that to 400.
public sealed class RewindTaskNotOwnedException(Guid taskId, Guid sourceRunId) : Exception(
    $"rewind of run {sourceRunId} refused: task {taskId} is not the run's to rewind -- another run holds it, " +
    "or it changed since it was read; wait for that run to finish or cancel it");
