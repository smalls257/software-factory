using System.Text.Json;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Core.Serialization;

namespace FactoryOrchestrator.Infrastructure.Persistence;

/// <summary>
/// JSONB serialization and Dapper row translation for per-project loop and intake configuration.
/// Kept in Infrastructure so Core models carry no serialization attributes and callers never
/// observe raw JsonElement structs.
/// </summary>
internal static class ProjectConfigJson
{
    private const string EmptyJsonObject = "{}";
    private const string DefaultIntakeMode = "manual_queue";

    private static readonly JsonSerializerOptions WireOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        PropertyNameCaseInsensitive = true,
    };

    public static string SerializeSlotOverrides(IReadOnlyDictionary<string, object?>? slotOverrides) =>
        slotOverrides is null || slotOverrides.Count == 0
            ? EmptyJsonObject
            : JsonSerializer.Serialize(slotOverrides, WireOptions);

    public static Dictionary<string, object?> DeserializeSlotOverrides(string? json)
    {
        if (IsEmptyObject(json)) return new Dictionary<string, object?>();

        using var document = JsonDocument.Parse(json!);
        if (document.RootElement.ValueKind != JsonValueKind.Object)
            throw new JsonException("Expected a JSON object for slot_overrides_json.");

        return UnwrapObject(document.RootElement);
    }

    public static string SerializeIntakeFilter(JiraIntakeFilter? filter) =>
        filter is null
            ? EmptyJsonObject
            : JsonSerializer.Serialize(filter, WireOptions);

    public static JiraIntakeFilter DeserializeIntakeFilter(string? json)
    {
        if (IsEmptyObject(json)) return new JiraIntakeFilter();

        var parsed = JsonSerializer.Deserialize<JiraIntakeFilter>(json!, WireOptions)
            ?? throw new JsonException("intake_filter_json deserialized to null.");

        return NormalizeIntakeFilter(parsed);
    }

    private static bool IsEmptyObject(string? json) =>
        string.IsNullOrWhiteSpace(json) || json.Trim() == EmptyJsonObject;

    private static JiraIntakeFilter NormalizeIntakeFilter(JiraIntakeFilter filter)
    {
        filter.IssueTypes ??= [];
        filter.Statuses ??= [];
        filter.IncludeLabels ??= [];
        filter.ExcludeLabels ??= [];
        filter.IntakeMode = string.IsNullOrWhiteSpace(filter.IntakeMode)
            ? DefaultIntakeMode
            : filter.IntakeMode;
        return filter;
    }

    private static Dictionary<string, object?> UnwrapObject(JsonElement element)
    {
        var unwrapped = new Dictionary<string, object?>();
        foreach (var property in element.EnumerateObject())
        {
            unwrapped[property.Name] = UnwrapElement(property.Value);
        }
        return unwrapped;
    }

    private static object? UnwrapElement(JsonElement element) => element.ValueKind switch
    {
        JsonValueKind.Array => element.EnumerateArray().Select(UnwrapElement).ToList(),
        JsonValueKind.Object => UnwrapObject(element),
        _ => JsonElementUnboxer.Unbox(element),
    };
}

internal sealed class ProjectRow
{
    public Guid Id { get; set; }
    public string Name { get; set; } = string.Empty;
    public string Description { get; set; } = string.Empty;
    public string Status { get; set; } = ProjectStatus.Active.ToString();
    public string Settings { get; set; } = "{}";
    public string? JiraProjectKey { get; set; }
    public string? DefaultLoopRef { get; set; }
    public string? DefaultEngine { get; set; }
    public string? SlotOverridesJson { get; set; } = "{}";
    public string? IntakeFilterJson { get; set; } = "{}";
    public DateTime CreatedAt { get; set; }
    public DateTime UpdatedAt { get; set; }

    public Project ToDomain() => new()
    {
        Id = Id, Name = Name, Description = Description,
        Status = Enum.Parse<ProjectStatus>(Status, ignoreCase: true),
        Settings = Settings, JiraProjectKey = JiraProjectKey,
        DefaultLoopRef = DefaultLoopRef, DefaultEngine = DefaultEngine,
        SlotOverrides = ProjectConfigJson.DeserializeSlotOverrides(SlotOverridesJson),
        IntakeFilter = ProjectConfigJson.DeserializeIntakeFilter(IntakeFilterJson),
        CreatedAt = CreatedAt, UpdatedAt = UpdatedAt,
    };
}
