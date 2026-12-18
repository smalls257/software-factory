using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;

namespace FactoryOrchestrator.Application.Runs;

public record GetRunTreeQuery(Guid RunId) : IQuery<RunTreeNode?>;

public sealed class GetRunTreeHandler(IRunRepository runs) : IQueryHandler<GetRunTreeQuery, RunTreeNode?>
{
    public async ValueTask<RunTreeNode?> Handle(GetRunTreeQuery query, CancellationToken ct) =>
        await runs.GetTreeAsync(query.RunId, ct);
}
