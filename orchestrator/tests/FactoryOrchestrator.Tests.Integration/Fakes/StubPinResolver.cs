using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Integration.Fakes;

/// <summary>
/// Resolves pinned loop refs ("name@version") in integration tests without a live context-service.
/// Throws KeyNotFoundException on bare or unknown refs so SubmitRun / TaskRunStarter error paths stay live.
/// </summary>
internal sealed class StubPinResolver : IPinResolver
{
    private readonly HashSet<string>? _allowed;

    public StubPinResolver(IEnumerable<string>? allowedLoopRefs = null) =>
        _allowed = allowedLoopRefs is null ? null : new HashSet<string>(allowedLoopRefs, StringComparer.Ordinal);

    public Task<PinResolution> ResolveAsync(
        string loopRef,
        string @namespace,
        IReadOnlyDictionary<string, object?> parameters,
        CancellationToken ct = default)
    {
        var at = loopRef.LastIndexOf('@');
        if (at <= 0 || at == loopRef.Length - 1 || !int.TryParse(loopRef[(at + 1)..], out _))
            throw new KeyNotFoundException($"loop ref '{loopRef}' must be 'name@version'");
        if (_allowed is not null && !_allowed.Contains(loopRef))
            throw new KeyNotFoundException($"unknown loop ref '{loopRef}'");
        return Task.FromResult(new PinResolution(Guid.NewGuid(), $"sha256:{loopRef}"));
    }
}
