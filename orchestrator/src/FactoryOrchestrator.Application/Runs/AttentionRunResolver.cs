namespace FactoryOrchestrator.Application.Runs;

/// <summary>
/// An attention item without a real run id renders as a row whose click requests
/// /api/runs/00000000-... and 404s. The worker knows the run it is executing and must say so;
/// guessing from the task's newest run could attach the item to the wrong attempt of a requeued task.
/// </summary>
public readonly record struct AttentionRunTarget(Guid? RunId, string? Error)
{
    public static AttentionRunTarget Found(Guid runId) => new(runId, null);
    public static AttentionRunTarget Rejected(string error) => new(null, error);
}

public static class AttentionRunResolver
{
    public static AttentionRunTarget Resolve(string? rawRunId)
    {
        if (string.IsNullOrWhiteSpace(rawRunId))
            return AttentionRunTarget.Rejected("run_id is required: name the run that raised the attention item");
        if (!Guid.TryParse(rawRunId, out var runId) || runId == Guid.Empty)
            return AttentionRunTarget.Rejected($"run_id '{rawRunId}' is not a valid run id");
        return AttentionRunTarget.Found(runId);
    }

    public static AttentionRunTarget ResolveTask(string? rawTaskId)
    {
        if (string.IsNullOrWhiteSpace(rawTaskId))
            return AttentionRunTarget.Rejected("task_id is required: name the task whose run raised the attention item");
        if (!Guid.TryParse(rawTaskId, out var taskId) || taskId == Guid.Empty)
            return AttentionRunTarget.Rejected($"task_id '{rawTaskId}' is not a valid task id");
        return AttentionRunTarget.Found(taskId);
    }
}
