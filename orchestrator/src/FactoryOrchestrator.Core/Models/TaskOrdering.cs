namespace FactoryOrchestrator.Core.Models;

/// How a new task relates to work already open in its repository.
public enum TaskOrdering
{
    /// Runs as soon as its stated dependencies allow.
    Independent,

    /// Also waits for the project's most recent open task in the same repo, so a planned series
    /// never has two runs editing one repository.
    AfterOpenRepoTasks,
}
