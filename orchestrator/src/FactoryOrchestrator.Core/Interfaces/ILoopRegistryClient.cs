using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Core.Interfaces;

public sealed record LoopVersionInfo(string Name, int Version, IReadOnlyList<DeclaredParam> Params);

// The registry answered, but with a version this tier cannot reason about (e.g. dict-shaped
// params, which context-service accepts as "no declared slots"). A named exception, not a bare
// InvalidOperationException, so create/patch can refuse the version by name (422) while the
// overview still degrades it to "update unknown" like any other unreadable answer.
public sealed class UnsupportedLoopVersionException(string loopRef, string reason)
    : InvalidOperationException($"loop version {loopRef} is unsupported: {reason}");

public interface ILoopRegistryClient
{
    /// version null = the latest published version (used only to report "update available").
    Task<Maybe<LoopVersionInfo>> GetVersionAsync(string name, int? version, CancellationToken ct);
}
