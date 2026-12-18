using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Runs;

public record GetRunQuery(Guid RunId) : IQuery<Run?>;

public sealed class GetRunHandler(IRunRepository runs) : IQueryHandler<GetRunQuery, Run?>
{
    public async ValueTask<Run?> Handle(GetRunQuery query, CancellationToken ct)
    {
        var run = await runs.GetByIdAsync(query.RunId, ct);
        return run.HasValue ? run.Value : null;
    }
}
