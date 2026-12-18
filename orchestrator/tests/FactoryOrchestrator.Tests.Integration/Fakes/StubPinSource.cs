using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Tests.Integration.Fakes;

/// <summary>Returns a minimal valid PinClosure snapshot for any pinned id without hitting context-service.</summary>
internal sealed class StubPinSource : IPinSource
{
    private const string MinimalClosure =
        """{"entry_node":"coder","nodes":[{"id":"coder","kind":"action","name":"coder","version":1,"config":{}}],"edges":[{"source":"coder","target":"END","condition":null}]}""";

    public Task<PinSnapshot> FetchAsync(Guid pinId, CancellationToken ct = default) =>
        Task.FromResult(new PinSnapshot(pinId, "sha256:stub", "{}", MinimalClosure));
}
