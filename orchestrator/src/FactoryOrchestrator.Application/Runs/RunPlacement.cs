using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Application.Runs;

/// Which level of the precedence named the engine. Reported to the caller and logged, never put
/// in the pin: two pins for identical run content would defeat the pin's content hash.
public enum PlacementSource { Run, Project, PlatformDefault }

/// Where a run executes and on what engine, both resolved once and written into the run's loop
/// params so the task row, the pin and the worker cannot disagree.
public sealed record RunPlacement(string SandboxMode, string Engine, PlacementSource EngineSource)
{
    public string EngineSourceWire => EngineSource switch
    {
        PlacementSource.Run => "run",
        PlacementSource.Project => "project",
        _ => "platform_default",
    };

    public Dictionary<string, object?> ApplyTo(IReadOnlyDictionary<string, object?>? loopParams)
    {
        var stamped = loopParams is null ? [] : new Dictionary<string, object?>(loopParams);
        stamped[PlacementParams.SandboxMode] = SandboxMode;
        stamped[PlacementParams.Engine] = Engine;
        return stamped;
    }
}

/// What the caller asked for, plus the project's own default. ProjectName only names the
/// project in a refusal.
public sealed record PlacementRequest(
    string? SandboxMode, string? Engine, string? ProjectDefaultEngine, string ProjectName);

/// Settings the third level and the validation read, snapshotted once so a decision cannot see
/// two versions of the settings table.
public sealed record PlatformPlacementSettings(
    string? DefaultSandboxMode,
    IReadOnlyDictionary<string, string> DefaultEngineBySandboxMode,
    IReadOnlyCollection<string> EngineIds)
{
    public static PlatformPlacementSettings From(IReadOnlyDictionary<string, string> settings) => new(
        settings.GetValueOrDefault(PlacementSettings.SandboxDefaultModeKey),
        PlacementSettings.SandboxModes
            .Select(mode => (mode, engine: settings.GetValueOrDefault(PlacementSettings.EngineDefaultKey(mode))))
            .Where(pair => !string.IsNullOrWhiteSpace(pair.engine))
            .ToDictionary(pair => pair.mode, pair => pair.engine!.Trim().ToLowerInvariant()),
        PlacementSettings.EngineLabels(settings).Keys.ToList());
}

/// Decides a run's sandbox mode and engine: request, then project default, then the platform
/// default for the sandbox mode. There is no fourth, hard-coded level.
public interface IRunPlacementResolver
{
    Task<Result<RunPlacement, SubmitRunFailure>> ResolveAsync(PlacementRequest request, CancellationToken ct);
}

public sealed class RunPlacementResolver(IFactorySettingsRepository settings) : IRunPlacementResolver
{
    public async Task<Result<RunPlacement, SubmitRunFailure>> ResolveAsync(PlacementRequest request, CancellationToken ct)
    {
        var platform = PlatformPlacementSettings.From(await settings.GetAllAsync(ct));
        return RunPlacementRules.Decide(request, platform);
    }
}

/// The precedence as a pure function of its inputs, so it is tested without a settings store.
public static class RunPlacementRules
{
    public static Result<RunPlacement, SubmitRunFailure> Decide(PlacementRequest request, PlatformPlacementSettings platform)
    {
        var sandboxMode = DecideSandboxMode(request, platform);
        if (sandboxMode.IsFailure)
            return Result.Failure<RunPlacement, SubmitRunFailure>(sandboxMode.Error);
        var engine = DecideEngine(request, platform, sandboxMode.Value);
        return engine.IsFailure
            ? Result.Failure<RunPlacement, SubmitRunFailure>(engine.Error)
            : new RunPlacement(sandboxMode.Value, engine.Value.Engine, engine.Value.Source);
    }

    private static Result<string, SubmitRunFailure> DecideSandboxMode(PlacementRequest request, PlatformPlacementSettings platform)
    {
        var mode = Normalize(request.SandboxMode) ?? Normalize(platform.DefaultSandboxMode);
        if (mode is null)
            return Refuse<string>(SubmitRunError.PlacementInvalid,
                $"no sandbox mode: the request named none and setting '{PlacementSettings.SandboxDefaultModeKey}' is empty");
        return PlacementSettings.SandboxModes.Contains(mode)
            ? mode
            : Refuse<string>(SubmitRunError.PlacementInvalid,
                $"sandbox mode '{mode}' is not one of [{string.Join(", ", PlacementSettings.SandboxModes)}]");
    }

    private static Result<(string Engine, PlacementSource Source), SubmitRunFailure> DecideEngine(
        PlacementRequest request, PlatformPlacementSettings platform, string sandboxMode)
    {
        var chosen = ChooseEngine(request, platform, sandboxMode);
        if (chosen is null)
            return Refuse<(string Engine, PlacementSource Source)>(SubmitRunError.EngineNotChosen,
                $"no engine named by the request or project '{request.ProjectName}', and setting " +
                $"'{PlacementSettings.EngineDefaultKey(sandboxMode)}' is empty");
        return platform.EngineIds.Contains(chosen.Value.Engine)
            ? chosen.Value
            : Refuse<(string Engine, PlacementSource Source)>(SubmitRunError.PlacementInvalid,
                $"engine '{chosen.Value.Engine}' (from {Wire(chosen.Value.Source)}) is not one of [{string.Join(", ", platform.EngineIds.Order())}]");
    }

    private static (string Engine, PlacementSource Source)? ChooseEngine(
        PlacementRequest request, PlatformPlacementSettings platform, string sandboxMode)
    {
        if (Normalize(request.Engine) is { } fromRun)
            return (fromRun, PlacementSource.Run);
        if (Normalize(request.ProjectDefaultEngine) is { } fromProject)
            return (fromProject, PlacementSource.Project);
        return platform.DefaultEngineBySandboxMode.TryGetValue(sandboxMode, out var fromPlatform)
            ? (fromPlatform, PlacementSource.PlatformDefault)
            : null;
    }

    private static string Wire(PlacementSource source) => source switch
    {
        PlacementSource.Run => "the run request",
        PlacementSource.Project => "the project default",
        _ => "the platform default",
    };

    private static string? Normalize(string? value) =>
        string.IsNullOrWhiteSpace(value) ? null : value.Trim().ToLowerInvariant();

    private static Result<T, SubmitRunFailure> Refuse<T>(SubmitRunError kind, string detail) =>
        Result.Failure<T, SubmitRunFailure>(new SubmitRunFailure(kind, detail));
}
