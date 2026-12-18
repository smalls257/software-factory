namespace FactoryOrchestrator.Core.Interfaces;

public interface IJiraAuthProvider
{
    Task<string> GetTokenAsync(CancellationToken ct = default);
}
