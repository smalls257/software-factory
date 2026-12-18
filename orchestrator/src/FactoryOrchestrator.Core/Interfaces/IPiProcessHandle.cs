namespace FactoryOrchestrator.Core.Interfaces;

/// <summary>
/// Owns one launched pi process. Callers write JSONL commands to StandardInput,
/// read lines from StandardOutput, and dispose when done. Richer protocol
/// (set_model, prompt, done-detection) belongs in PiSession above this layer.
/// </summary>
public interface IPiProcessHandle : IAsyncDisposable
{
    TextWriter StandardInput { get; }
    TextReader StandardOutput { get; }
    bool HasExited { get; }

    /// <summary>The last lines the process wrote to stderr, for explaining why it stopped.</summary>
    string RecentErrorOutput => "";

    Task WaitForExitAsync(CancellationToken ct);
}
