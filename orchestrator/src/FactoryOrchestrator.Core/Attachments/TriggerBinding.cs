using System.Text.Json;
using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Core.Attachments;

[JsonPolymorphic(TypeDiscriminatorPropertyName = "kind")]
[JsonDerivedType(typeof(Literal), "value")]
[JsonDerivedType(typeof(FromEvent), "from_event")]
public abstract record TriggerBinding
{
    private TriggerBinding() { }
    public sealed record Literal([property: JsonPropertyName("value")] JsonElement Value) : TriggerBinding
    {
        public bool Equals(Literal? other) => other is not null && Value.GetRawText() == other.Value.GetRawText();
        public override int GetHashCode() => Value.GetRawText().GetHashCode();
    }
    public sealed record FromEvent([property: JsonPropertyName("field")] string Field) : TriggerBinding;
}

public static class TriggerBindings
{
    // Intake refuses a firing whose payload lacks a bound field (rejected_payload), so a
    // missing field here means a caller skipped intake — a programmer error, not an outcome.
    public static IReadOnlyDictionary<string, object?> Resolve(
        IReadOnlyDictionary<string, TriggerBinding> bindings, IReadOnlyDictionary<string, string> eventPayload) =>
        bindings.ToDictionary(b => b.Key, b => ValueOf(b.Value, eventPayload));

    public static IReadOnlySet<string> EventFieldsUsed(IReadOnlyDictionary<string, TriggerBinding> bindings) =>
        bindings.Values.OfType<TriggerBinding.FromEvent>().Select(b => b.Field).ToHashSet();

    private static object? ValueOf(TriggerBinding binding, IReadOnlyDictionary<string, string> payload) => binding switch
    {
        TriggerBinding.Literal literal => literal.Value,
        TriggerBinding.FromEvent fromEvent => payload.TryGetValue(fromEvent.Field, out var value)
            ? value
            : throw new InvalidOperationException($"event field '{fromEvent.Field}' missing at resolve time"),
        _ => throw new ArgumentOutOfRangeException(nameof(binding), binding, "unknown binding"),
    };
}
