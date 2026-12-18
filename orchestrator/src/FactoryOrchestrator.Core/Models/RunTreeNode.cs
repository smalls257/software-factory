namespace FactoryOrchestrator.Core.Models;

// Recursive view of a run plus its children. Used by /api/runs/{id}/tree to
// render lifecycle parent → child-task relationships as a single payload.
public sealed record RunTreeNode(Run Run, IReadOnlyList<RunTreeNode> Children);
