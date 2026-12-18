using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Core.Models;

public class RunOutputChunk
{
    public long Seq { get; init; }
    public string Stream { get; init; } = "stdout";
    public string Content { get; init; } = string.Empty;
    public string Node { get; init; } = string.Empty;

    /// <summary>The run cycle that produced the chunk; null for chunks stored before cycles were recorded.</summary>
    [JsonPropertyName("cycle_number")]
    public int? CycleNumber { get; init; }
}
