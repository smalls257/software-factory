namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Cuts an immutable Pin for `loopRef` ("name@version") and returns its provenance. Application
/// depends on this interface only -- never on the Pin wire model or context-service's HTTP
/// shape. The worker pulls the closure by pin id, so the submit path needs no graph or node
/// JSON (Buffer -- Core reasons about "a loop ref resolved to an identified, hashed pin").
/// </summary>
public interface IPinResolver
{
    Task<PinResolution> ResolveAsync(
        string loopRef,
        string @namespace,
        IReadOnlyDictionary<string, object?> parameters,
        CancellationToken ct = default);
}

/// <summary>The pin's id and content hash, stamped on the run so every cycle executes the same closure.</summary>
public sealed record PinResolution(Guid PinId, string ContentHash);
