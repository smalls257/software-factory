namespace FactoryOrchestrator.Infrastructure.Pi;

/// <summary>
/// pi gave up on a turn (retries exhausted or a non-retryable provider error). The message is
/// the provider's own error so the conversation shows why, not an empty answer.
/// </summary>
public sealed class PiTurnFailedException(string providerError) : InvalidOperationException(providerError)
{
    public string ProviderError { get; } = providerError;
}
