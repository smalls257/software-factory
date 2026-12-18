using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.Composition;

/// <summary>
/// Adapts <see cref="IPinClient"/> (cuts the Pin over HTTP) to the Core-facing
/// <see cref="IPinResolver"/> seam, so Application never sees the Pin wire DTO or
/// context-service's HTTP shape -- only the pin id and content hash.
/// </summary>
public sealed class PinResolver(IPinClient pinClient) : IPinResolver
{
    public async Task<PinResolution> ResolveAsync(
        string loopRef,
        string @namespace,
        IReadOnlyDictionary<string, object?> parameters,
        CancellationToken ct = default)
    {
        var pin = await pinClient.CutPinAsync(ParseLoopRef(loopRef), @namespace, parameters, ct);
        return new PinResolution(pin.Id, pin.ContentHash);
    }

    // Same "name@version" grammar HttpPinClient.BuildRequestBody composes back into a wire
    // string -- parsed once here so the submit path and the pin-cut wire body never drift
    // out of agreement on what a loop ref looks like.
    private static LoopRef ParseLoopRef(string loopRef)
    {
        var parts = loopRef.Split('@', 2);
        if (parts.Length != 2 || parts[0].Length == 0 || !int.TryParse(parts[1], out var version))
            throw new InvalidLoopRefException(
                $"loop ref '{loopRef}' must be 'name@version' with an exact integer version");
        return new LoopRef(parts[0], version);
    }
}
