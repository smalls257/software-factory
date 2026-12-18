using System.Text.Json;
using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Core.Models;

public class Run
{
    public Guid Id { get; set; }
    public Guid TaskId { get; set; }
    // The claim the run's task was made Running under when the run was started -- carried in
    // from that write, never re-read at insert. Null for a lifecycle task, born Running under no claim.
    // An internal ownership token, never part of an API response.
    [JsonIgnore]
    public Guid? ClaimId { get; set; }
    // The persisted runs.status column: queued -> running -> (waiting_gate ->) terminal. The
    // cycle-lease walker writes it in the same transaction as every cycle transition.
    public RunStatus Status { get; set; } = RunStatus.Queued;
    public int Attempt { get; set; } = 1;
    public string? PrUrl { get; set; }
    public string? Error { get; set; }
    public int? ProcessId { get; set; }
    public string? ContainerId { get; set; }
    public DateTime StartedAt { get; set; }
    public DateTime? CompletedAt { get; set; }
    public string? AgentOutput { get; set; }

    // Serialized as inline JSON so the frontend receives an object, not a string.
    [JsonConverter(typeof(RawJsonStringConverter))]
    public string? GraphSnapshot { get; set; }

    // Rewind provenance
    public Guid? RewoundFromRunId { get; set; }

    public string? RewindToSha { get; set; }
    public string? StartNode { get; set; }

    public Guid? ParentRunId { get; set; }

    // Composition-core provenance: which Pin produced this run. Null means the run
    // predates pins, which is different from "pinned to nothing" -- see migration 40.
    public Guid? PinId { get; set; }
    public string? PinContentHash { get; set; }

    // Run-level dropped-event count, persisted once at completion (migration 42).
    // Null means "never measured" (e.g. a run that predates this column, or one
    // whose terminal write never carried a count) -- distinct from a real 0.
    public int? DroppedEvents { get; set; }

    // How many cycles the run completed, and the terminator's own reason string
    // ("completed", "converged:<metric>", "max_cycles_reached", or a failure reason).
    public int? CyclesCompleted { get; set; }
    public string? TerminationReason { get; set; }

    // Raw JSON so Dapper reads JSONB as a string and the API serializes it
    // inline via RawJsonStringConverter. Matches GraphSnapshot's shape.
    [JsonConverter(typeof(RawJsonStringConverter))]
    public string? FailureReason { get; set; }

    // The sandbox a failed run left for a person to take over, and when it is deleted. Both null
    // means nothing is kept (migration 65).
    public string? KeptSandboxName { get; set; }
    public DateTimeOffset? KeptSandboxExpiresAt { get; set; }

    public FactoryTask? Task { get; set; }
    public List<RunStep> Steps { get; set; } = [];
}

// Writes a string? property as raw JSON rather than a quoted string, so
// graph snapshots serialize as {…} not "{…}" in API responses.
internal sealed class RawJsonStringConverter : JsonConverter<string?>
{
    public override string? Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
    {
        if (reader.TokenType == JsonTokenType.Null) return null;
        using var doc = JsonDocument.ParseValue(ref reader);
        return doc.RootElement.GetRawText();
    }

    public override void Write(Utf8JsonWriter writer, string? value, JsonSerializerOptions options)
    {
        if (value is null) writer.WriteNullValue();
        else writer.WriteRawValue(value);
    }
}

public class RunStep
{
    public Guid Id { get; set; }
    public Guid RunId { get; set; }
    public string NodeName { get; set; } = string.Empty;
    public string Status { get; set; } = string.Empty;
    public DateTime? StartedAt { get; set; }
    public DateTime? CompletedAt { get; set; }
    public string? Output { get; set; }
    public string? CommitSha { get; set; }
    public string? Metadata { get; set; }

    /// <summary>
    /// Which pass of a repeating run this step ran in.
    /// </summary>
    public int? CycleNumber { get; set; }
}
