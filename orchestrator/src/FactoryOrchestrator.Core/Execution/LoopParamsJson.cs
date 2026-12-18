using System.Text.Json;
using CSharpFunctionalExtensions;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>
/// Reads the loop parameter bindings stored on a task (FactoryTask.LoopParamsJson) back into the
/// dictionary a pin cut takes. Lives in Core because Application may not parse persisted JSON.
/// </summary>
public static class LoopParamsJson
{
    public static Result<IReadOnlyDictionary<string, object?>> Parse(string? json)
    {
        if (string.IsNullOrWhiteSpace(json))
            return Result.Success<IReadOnlyDictionary<string, object?>>(new Dictionary<string, object?>());
        try
        {
            var parsed = JsonSerializer.Deserialize<Dictionary<string, object?>>(json);
            return Result.Success<IReadOnlyDictionary<string, object?>>(parsed ?? new Dictionary<string, object?>());
        }
        catch (JsonException ex)
        {
            return Result.Failure<IReadOnlyDictionary<string, object?>>($"loop params are not a JSON object: {ex.Message}");
        }
    }
}
