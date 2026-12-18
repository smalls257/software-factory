namespace FactoryOrchestrator.Core.Models;

// The persisted runs.status vocabulary. Waiting gate holds no worker and no sandbox: the run
// resumes (back to Queued) when a human decision lands.
public enum RunStatus
{
    Queued,
    Running,
    WaitingGate,
    Completed,
    Failed,
    Cancelled
}

public enum FactoryTaskStatus
{
    Queued,   // 0 = default; uninitialized FactoryTask lands here safely
    Hold,
    Running,
    Completed,
    Failed,
    Cancelled
}

public enum TaskPriority
{
    Low = 0,
    Normal = 1,
    High = 2,
    Critical = 3
}

public enum ProjectStatus
{
    Active,
    Archived
}

public enum GoalStatus
{
    Active,
    Completed,
    Abandoned
}
