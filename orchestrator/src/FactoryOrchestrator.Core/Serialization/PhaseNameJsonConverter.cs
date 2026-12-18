using System.Text.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Core.Serialization;

// Lives outside Models/ because Models forbids throw statements (ORCH-CORE-R008):
// PhaseName has no None/empty sentinel, so a null JSON token at this site is a
// schema contract violation, not an absent value, and must surface loudly.
public sealed class PhaseNameJsonConverter : JsonConverter<PhaseName>
{
    public override PhaseName Read(ref Utf8JsonReader reader, Type typeToConvert, JsonSerializerOptions options)
    {
        var raw = reader.GetString() ?? throw new JsonException("PhaseName cannot be null");
        return new PhaseName(raw);
    }

    public override void Write(Utf8JsonWriter writer, PhaseName value, JsonSerializerOptions options)
        => writer.WriteStringValue(value.Value);
}
