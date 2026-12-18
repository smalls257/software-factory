using System.Text.Json;

namespace FactoryOrchestrator.Core.Serialization;

/// <summary>
/// Converts JsonElement values to the closest .NET primitives.
///
/// System.Text.Json deserializes IReadOnlyDictionary&lt;string, object?&gt; values as
/// JsonElement. Without unboxing, consumers see wrappers that break `val as string`
/// and equality checks. This utility centralizes unboxing so loop and config code
/// share one implementation.
/// </summary>
public static class JsonElementUnboxer
{
    public static object? Unbox(object? val) => val switch
    {
        JsonElement je => je.ValueKind switch
        {
            JsonValueKind.String => je.GetString(),
            JsonValueKind.Number => je.TryGetInt64(out var i) ? (object)i : je.GetDouble(),
            JsonValueKind.True => true,
            JsonValueKind.False => false,
            JsonValueKind.Null or JsonValueKind.Undefined => null,
            _ => je,
        },
        _ => val,
    };
}
