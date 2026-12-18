using System.Text.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// The wire shape of triggers.runtime_json. Kept apart from <see cref="TriggerRuntime"/> so the
/// pure decider type carries no serialization attributes and the column's key names stay a
/// persistence decision.
/// </summary>
internal static class TriggerRuntimeJson
{
    public const string IdleJson = """{"in_flight":[],"pending_firing_id":null,"awaiting_approval":[],"pending_approved":false}""";

    public static TriggerRuntime Parse(string json)
    {
        var wire = JsonSerializer.Deserialize<Wire>(json)
            ?? throw new JsonException("triggers.runtime_json deserialized to null");
        return new TriggerRuntime(
            wire.InFlight.Select(r => new InFlightRun(r.FiringId, r.RunId)).ToList(),
            wire.PendingFiringId, wire.AwaitingApproval, wire.PendingApproved);
    }

    public static string Serialize(TriggerRuntime runtime) => JsonSerializer.Serialize(new Wire(
        runtime.InFlight.Select(r => new WireRun(r.FiringId, r.RunId)).ToList(),
        runtime.PendingFiringId, runtime.AwaitingApproval.ToList(), runtime.PendingApproved));

    private sealed record Wire(
        [property: JsonPropertyName("in_flight")] List<WireRun> InFlight,
        [property: JsonPropertyName("pending_firing_id")] Guid? PendingFiringId,
        [property: JsonPropertyName("awaiting_approval")] List<Guid> AwaitingApproval,
        [property: JsonPropertyName("pending_approved")] bool PendingApproved = false);

    private sealed record WireRun(
        [property: JsonPropertyName("firing_id")] Guid FiringId,
        [property: JsonPropertyName("run_id")] Guid? RunId);
}
