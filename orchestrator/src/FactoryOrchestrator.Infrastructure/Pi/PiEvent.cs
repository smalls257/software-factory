using System.Text.Json;

namespace FactoryOrchestrator.Infrastructure.Pi;

/// <summary>The fields of one pi RPC stdout line that turn handling needs, read once.</summary>
internal sealed record PiEvent(
    string? Type, string? Token, string? FailedWith, bool? RetrySucceeded,
    int? Attempt, int? MaxAttempts, string? ErrorMessage, string? FinalError)
{
    // A turn that calls tools holds several assistant messages; each start discards the text
    // before it, so the reply is the final answer rather than the narration leading up to it.
    public bool StartsAssistantMessage { get; init; }

    /// <summary>Null for lines that are not JSON objects (entrypoint chatter on the same pipe).</summary>
    public static PiEvent? Parse(string line)
    {
        try
        {
            using var doc = JsonDocument.Parse(line);
            return doc.RootElement.ValueKind == JsonValueKind.Object ? FromRoot(doc.RootElement) : null;
        }
        catch (JsonException) { return null; }
    }

    private static PiEvent FromRoot(JsonElement root)
    {
        var type = Text(root, "type");
        var startsAssistantMessage = type == "message_start"
            && root.TryGetProperty("message", out var message) && Text(message, "role") == "assistant";
        return new PiEvent(
            type, ReadToken(root, type), type == "agent_end" ? ReadFinalError(root) : null,
            root.TryGetProperty("success", out var ok) && ok.ValueKind is JsonValueKind.True or JsonValueKind.False ? ok.GetBoolean() : null,
            Number(root, "attempt"), Number(root, "maxAttempts"), Text(root, "errorMessage"), Text(root, "finalError"))
        { StartsAssistantMessage = startsAssistantMessage };
    }

    // The last assistant message decides the attempt: earlier ones in the list are history.
    private static string? ReadFinalError(JsonElement root)
    {
        if (!root.TryGetProperty("messages", out var messages) || messages.ValueKind != JsonValueKind.Array) return null;
        var lastAssistant = messages.EnumerateArray().LastOrDefault(m => Text(m, "role") == "assistant");
        if (lastAssistant.ValueKind != JsonValueKind.Object || Text(lastAssistant, "stopReason") != "error") return null;
        return Text(lastAssistant, "errorMessage") ?? "the model returned an error without a message";
    }

    private static string? ReadToken(JsonElement root, string? type)
    {
        // pi 0.57.1: text deltas arrive as message_update.assistantMessageEvent.delta
        if (type == "message_update" &&
            root.TryGetProperty("assistantMessageEvent", out var evt) &&
            Text(evt, "type") == "text_delta" &&
            evt.TryGetProperty("delta", out var delta))
            return delta.GetString() ?? string.Empty;

        // legacy / local-pi fallback: top-level text_delta or text events
        return type is "text_delta" or "text" && root.TryGetProperty("text", out var text)
            ? text.GetString() ?? string.Empty
            : null;
    }

    private static string? Text(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static int? Number(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.Number ? value.GetInt32() : null;
}
