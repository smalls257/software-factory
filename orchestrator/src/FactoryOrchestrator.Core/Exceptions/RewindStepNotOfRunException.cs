namespace FactoryOrchestrator.Core.Exceptions;

// A rewind resets its run's branch to one of that run's own commits. A step of another run names
// a commit from another branch (or another task's): rewinding to it would graft foreign work onto
// this task. A bad request (400), refused before anything is taken or started.
public sealed class RewindStepNotOfRunException(Guid stepId, Guid stepRunId, Guid sourceRunId)
    : ArgumentException($"step {stepId} belongs to run {stepRunId}, not to run {sourceRunId}; a rewind goes back to one of its own run's steps");
