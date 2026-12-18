using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Tasks;

/// <summary>
/// One row in the task's unified activity stream. <see cref="Seq"/> is the
/// global BIGSERIAL <c>run_output_chunks.id</c> — natural cross-run ordering
/// without trusting per-run timestamps. <see cref="Source"/> tags whether
/// the chunk came from a run of this task or from a child run it spawned.
/// </summary>
public sealed record TaskActivityEntry(
    long Seq,
    string Source,
    Guid RunId,
    string Node,
    string Stream,
    string Content);

public sealed record GetTaskActivityQuery(
    Guid TaskId,
    long AfterSeq,
    int Limit) : IQuery<IReadOnlyList<TaskActivityEntry>>;

public sealed class GetTaskActivityHandler(
    ITaskRepository tasks,
    IRunRepository runs,
    IRunOutputRepository runOutput) : IQueryHandler<GetTaskActivityQuery, IReadOnlyList<TaskActivityEntry>>
{
    private const string RunSource = "run";
    private const string ChildRunSource = "child_run";

    public async ValueTask<IReadOnlyList<TaskActivityEntry>> Handle(GetTaskActivityQuery q, CancellationToken ct)
    {
        var taskMaybe = await tasks.GetByIdAsync(q.TaskId, ct);
        if (taskMaybe.HasNoValue) return Array.Empty<TaskActivityEntry>();

        var sourceMap = await BuildSourceMap(taskMaybe.Value, ct);
        var merged = await CollectChunks(sourceMap, q.AfterSeq, q.Limit, ct);
        return merged.OrderBy(e => e.Seq).Take(q.Limit).ToList();
    }

    // Own runs first, then the child runs they spawned: a child's output belongs to the task
    // that caused it, and TryAdd keeps a run in the source it was first found under.
    private async Task<Dictionary<Guid, string>> BuildSourceMap(FactoryTask task, CancellationToken ct)
    {
        var ownRuns = await runs.ListAsync(task.Id, ct);
        var map = ownRuns.ToDictionary(r => r.Id, _ => RunSource);
        foreach (var run in ownRuns)
            foreach (var child in await runs.ListChildrenAsync(run.Id, ct))
                map.TryAdd(child.Id, ChildRunSource);
        return map;
    }

    private async Task<List<TaskActivityEntry>> CollectChunks(
        Dictionary<Guid, string> sourceMap, long afterSeq, int limit, CancellationToken ct)
    {
        var merged = new List<TaskActivityEntry>();
        foreach (var (runId, source) in sourceMap)
        {
            var (chunks, _) = await runOutput.GetAfterAsync(runId, afterSeq, limit, ct);
            foreach (var c in chunks)
                merged.Add(new TaskActivityEntry(c.Seq, source, runId, c.Node, c.Stream, c.Content));
        }
        return merged;
    }
}
