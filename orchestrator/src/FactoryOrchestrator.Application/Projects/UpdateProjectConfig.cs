using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Core.Serialization;
using Mediator;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Projects;

public enum UpdateProjectConfigError
{
    ProjectNotFound,
    InvalidIntakeMode,
}

public sealed record UpdateProjectConfigCommand(
    Guid ProjectId,
    string? DefaultLoopRef,
    IReadOnlyDictionary<string, object?>? SlotOverrides,
    JiraIntakeFilter? IntakeFilter,
    string? JiraProjectKey,
    string? DefaultEngine = null) : ICommand<Result<Project, UpdateProjectConfigError>>;

public sealed class UpdateProjectConfigHandler(
    IProjectRepository projects,
    ILogger<UpdateProjectConfigHandler> logger)
    : ICommandHandler<UpdateProjectConfigCommand, Result<Project, UpdateProjectConfigError>>
{
    private const string ManualQueueMode = "manual_queue";
    private const string AutoRunMode = "auto_run";

    public async ValueTask<Result<Project, UpdateProjectConfigError>> Handle(
        UpdateProjectConfigCommand cmd, CancellationToken ct)
    {
        var filterResult = NormalizeFilter(cmd.IntakeFilter);
        if (filterResult.IsFailure)
        {
            logger.LogWarning("Rejected invalid intakeMode for project {ProjectId}", cmd.ProjectId);
            return Result.Failure<Project, UpdateProjectConfigError>(filterResult.Error);
        }

        var projectMaybe = await projects.GetByIdAsync(cmd.ProjectId, ct);
        if (projectMaybe.HasNoValue)
        {
            logger.LogWarning("Cannot update config; project {ProjectId} was not found", cmd.ProjectId);
            return Result.Failure<Project, UpdateProjectConfigError>(UpdateProjectConfigError.ProjectNotFound);
        }

        var defaultLoop = TrimOrNull(cmd.DefaultLoopRef);
        var jiraKey = TrimOrNull(cmd.JiraProjectKey);
        // Not checked against the engine list here: the run-time resolver is the one judge of
        // engines, and refuses a stale default with the project named.
        var defaultEngine = TrimOrNull(cmd.DefaultEngine)?.ToLowerInvariant();
        var slots = NormalizeSlots(cmd.SlotOverrides);

        await projects.UpdateConfigAsync(cmd.ProjectId, defaultLoop, slots, filterResult.Value, jiraKey, defaultEngine, ct);
        logger.LogInformation(
            "Updated config for project {ProjectId} (defaultLoop={DefaultLoopRef}, jiraKey={JiraProjectKey}, defaultEngine={DefaultEngine})",
            cmd.ProjectId, defaultLoop ?? "none", jiraKey ?? "none", defaultEngine ?? "none");

        return ApplyToProject(projectMaybe.Value, defaultLoop, slots, filterResult.Value, jiraKey, defaultEngine);
    }

    private static Project ApplyToProject(
        Project project,
        string? defaultLoop,
        Dictionary<string, object?> slots,
        JiraIntakeFilter filter,
        string? jiraKey,
        string? defaultEngine)
    {
        project.DefaultLoopRef = defaultLoop;
        project.SlotOverrides = slots;
        project.IntakeFilter = filter;
        project.JiraProjectKey = jiraKey;
        project.DefaultEngine = defaultEngine;
        project.UpdatedAt = DateTime.UtcNow;
        return project;
    }

    private static Result<JiraIntakeFilter, UpdateProjectConfigError> NormalizeFilter(JiraIntakeFilter? raw)
    {
        if (raw is null)
            return new JiraIntakeFilter();

        var mode = string.IsNullOrWhiteSpace(raw.IntakeMode) ? ManualQueueMode : raw.IntakeMode.Trim();
        if (mode is not (ManualQueueMode or AutoRunMode))
            return Result.Failure<JiraIntakeFilter, UpdateProjectConfigError>(UpdateProjectConfigError.InvalidIntakeMode);

        return new JiraIntakeFilter
        {
            IssueTypes = CleanList(raw.IssueTypes),
            Statuses = CleanList(raw.Statuses),
            IncludeLabels = CleanList(raw.IncludeLabels),
            ExcludeLabels = CleanList(raw.ExcludeLabels),
            ParentEpic = TrimOrNull(raw.ParentEpic),
            IntakeMode = mode,
        };
    }

    private static List<string> CleanList(IEnumerable<string>? items) =>
        items is null
            ? []
            : items.Where(s => !string.IsNullOrWhiteSpace(s)).Select(s => s.Trim()).Distinct().ToList();

    private static Dictionary<string, object?> NormalizeSlots(IReadOnlyDictionary<string, object?>? raw)
    {
        var result = new Dictionary<string, object?>();
        if (raw is null) return result;

        foreach (var (key, value) in raw)
        {
            if (string.IsNullOrWhiteSpace(key)) continue;
            result[key.Trim()] = UnboxDeep(value);
        }
        return result;
    }

    private static object? UnboxDeep(object? value) => value switch
    {
        JsonElement { ValueKind: JsonValueKind.Array } arr =>
            arr.EnumerateArray().Select(item => UnboxDeep(item)).ToList(),
        JsonElement { ValueKind: JsonValueKind.Object } obj =>
            obj.EnumerateObject().ToDictionary(p => p.Name, p => UnboxDeep(p.Value)),
        _ => JsonElementUnboxer.Unbox(value),
    };

    private static string? TrimOrNull(string? value) =>
        string.IsNullOrWhiteSpace(value) ? null : value.Trim();
}
