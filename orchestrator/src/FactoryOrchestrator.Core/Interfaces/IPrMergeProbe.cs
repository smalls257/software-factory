namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>Asks the code host whether a pull request has been merged; throws when it cannot tell.</summary>
public interface IPrMergeProbe
{
    Task<bool> IsMergedAsync(string repo, int prNumber, CancellationToken ct = default);
}
