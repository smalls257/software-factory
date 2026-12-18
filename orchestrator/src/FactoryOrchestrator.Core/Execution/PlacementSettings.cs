using System.Text.Json;

namespace FactoryOrchestrator.Core.Execution;

/// The factory_settings keys that decide where and on what engine a run executes. Core owns them
/// so the Application resolver and the Api settings endpoints cannot spell them differently.
/// Every value lives in the settings table (seeded by migration); nothing here is a default.
public static class PlacementSettings
{
    public const string SandboxDefaultModeKey = "sandbox.default_mode";
    private const string EngineDefaultPrefix = "engine.default.";
    private const string EngineLabelPrefix = "engine.label.";

    public static readonly IReadOnlyList<string> SandboxModes = ["docker", "local", "codespaces"];

    public static string EngineDefaultKey(string sandboxMode) => EngineDefaultPrefix + sandboxMode;

    public static string EngineLabelKey(string engineId) => EngineLabelPrefix + engineId;

    /// The engines the platform offers are the ones that have a label row: one row per engine,
    /// so no JSON catalog has to be parsed outside its owner.
    public static IReadOnlyDictionary<string, string> EngineLabels(IReadOnlyDictionary<string, string> settings) =>
        settings
            .Where(kv => kv.Key.StartsWith(EngineLabelPrefix, StringComparison.Ordinal) && kv.Value.Length > 0)
            .ToDictionary(kv => kv.Key[EngineLabelPrefix.Length..], kv => kv.Value);
}

/// The reserved run-param keys the resolver fills so the task row, the pin and the worker agree.
public static class PlacementParams
{
    public const string SandboxMode = "sandbox_mode";
    public const string Engine = "engine";

    /// Per-run, like placement: a loop version must not freeze whether a failed run's sandbox
    /// is handed to a person, so the Loop may not declare it and a trigger may bind it.
    public const string KeepSandboxOnFailure = "keep_sandbox_on_failure";

    /// A param's text, whether it arrived as a string or as the JsonElement a request body or a
    /// stored task's params deserialize to. Anything else is not a placement value.
    public static string? TextOf(IReadOnlyDictionary<string, object?>? loopParams, string key) =>
        loopParams is not null && loopParams.TryGetValue(key, out var value)
            ? value switch { string text => text, JsonElement { ValueKind: JsonValueKind.String } json => json.GetString(), _ => null }
            : null;
}
