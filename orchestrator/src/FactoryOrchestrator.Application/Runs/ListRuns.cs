using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Runs;

public record ListRunsQuery(
    Guid? TaskId = null,
    RunStatus? Status = null,
    int Page = 1,
    int Limit = 25,
    Guid? ProjectId = null,
    string? LoopRef = null,
    string? Search = null) : IQuery<PagedRuns>;

public record PagedRuns(IReadOnlyList<Run> Items, int Total, int Page, int Limit);

public sealed class ListRunsHandler(IRunRepository runs) : IQueryHandler<ListRunsQuery, PagedRuns>
{
    public const int MaxPageLimit = 200;

    public async ValueTask<PagedRuns> Handle(ListRunsQuery query, CancellationToken ct)
    {
        var page = Math.Max(1, query.Page);
        var limit = Math.Clamp(query.Limit, 1, MaxPageLimit);
        var offset = (page - 1) * limit;
        var (items, total) = await runs.ListPagedAsync(
            query.TaskId, query.Status, limit, offset, query.ProjectId, query.LoopRef, query.Search, ct);
        return new PagedRuns(items, total, page, limit);
    }
}
