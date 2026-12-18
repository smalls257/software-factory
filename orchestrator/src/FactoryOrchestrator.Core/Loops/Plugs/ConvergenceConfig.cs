using System.Text.Json;

namespace FactoryOrchestrator.Core.Loops.Plugs;

// Shared parser for snapshot.CycleConfig.Convergence JSON. ConvergenceTerminator
// and PinCycleTermination both read this shape; route through here so the schema
// lives in one place. Throws InvalidOperationException with a
// shape-named message on any malformed field — callers treat that as a config
// programming error, not a recoverable failure.
public static class ConvergenceConfig
{
    public static void Parse(
        JsonElement json,
        out string metric,
        out double threshold,
        out int window)
    {
        metric = ReadStringProperty(json, "metric");
        threshold = ReadDoubleProperty(json, "threshold");
        window = ReadIntProperty(json, "window");
    }

    private static string ReadStringProperty(JsonElement json, string name)
    {
        if (!json.TryGetProperty(name, out var prop) || prop.ValueKind != JsonValueKind.String)
            throw new InvalidOperationException($"convergence.{name} must be a string");
        return prop.GetString()!;
    }

    private static double ReadDoubleProperty(JsonElement json, string name)
    {
        if (!json.TryGetProperty(name, out var prop) || prop.ValueKind != JsonValueKind.Number)
            throw new InvalidOperationException($"convergence.{name} must be a number");
        return prop.GetDouble();
    }

    private static int ReadIntProperty(JsonElement json, string name)
    {
        if (!json.TryGetProperty(name, out var prop) || prop.ValueKind != JsonValueKind.Number)
            throw new InvalidOperationException($"convergence.{name} must be an int");
        if (!prop.TryGetInt32(out var value))
            throw new InvalidOperationException($"convergence.{name} must be an int");
        return value;
    }
}
