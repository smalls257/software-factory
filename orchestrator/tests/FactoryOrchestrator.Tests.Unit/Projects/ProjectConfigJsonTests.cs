using System.Text.Json;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Persistence;

namespace FactoryOrchestrator.Tests.Unit.Projects;

public class ProjectConfigJsonTests
{
    [Fact]
    public void SerializeSlotOverrides_ReturnsEmptyObject_WhenNullOrEmpty()
    {
        Assert.Equal("{}", ProjectConfigJson.SerializeSlotOverrides(null));
        Assert.Equal("{}", ProjectConfigJson.SerializeSlotOverrides(new Dictionary<string, object?>()));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("{}")]
    [InlineData("  {}  ")]
    [InlineData("{   }")]
    public void DeserializeSlotOverrides_ReturnsEmptyDictionary_WhenNullWhitespaceOrEmptyObject(string? rawJson)
    {
        Assert.Empty(ProjectConfigJson.DeserializeSlotOverrides(rawJson));
    }

    [Fact]
    public void DeserializeSlotOverrides_UnwrapsPrimitives_WithoutRawJsonElements()
    {
        const string payload = """{"model":"claude","max_cycles":5,"ratio":0.75,"strict":true,"disabled":false,"note":null}""";
        var overrides = ProjectConfigJson.DeserializeSlotOverrides(payload);

        Assert.Equal("claude", overrides["model"]);
        Assert.Equal(5L, overrides["max_cycles"]);
        Assert.Equal(0.75d, overrides["ratio"]);
        Assert.Equal(true, overrides["strict"]);
        Assert.Equal(false, overrides["disabled"]);
        Assert.Null(overrides["note"]);
        Assert.All(overrides.Values.Where(v => v is not null), v => Assert.IsNotType<JsonElement>(v));
    }

    [Fact]
    public void DeserializeSlotOverrides_UnwrapsNestedListsAndDictionaries()
    {
        const string payload = """{"tags":["fast",2,null],"nested":{"enabled":true,"limit":10}}""";
        var overrides = ProjectConfigJson.DeserializeSlotOverrides(payload);

        var tags = Assert.IsType<List<object?>>(overrides["tags"]);
        Assert.Equal(["fast", 2L, null], tags);
        var nested = Assert.IsType<Dictionary<string, object?>>(overrides["nested"]);
        Assert.Equal(true, nested["enabled"]);
        Assert.Equal(10L, nested["limit"]);
        AssertNoJsonElement(overrides);
    }

    [Fact]
    public void DeserializeSlotOverrides_UnwrapsDeeplyNestedArraysAndDictionaries_WithoutJsonElements()
    {
        const string payload = """{"stages":[{"name":"code","args":["--strict",{"retries":2,"flags":[true,null]}]}]}""";
        var overrides = ProjectConfigJson.DeserializeSlotOverrides(payload);

        var stages = Assert.IsType<List<object?>>(overrides["stages"]);
        var stage = Assert.IsType<Dictionary<string, object?>>(Assert.Single(stages));
        var args = Assert.IsType<List<object?>>(stage["args"]);
        var nestedOpts = Assert.IsType<Dictionary<string, object?>>(args[1]);
        Assert.Equal("code", stage["name"]);
        Assert.Equal("--strict", args[0]);
        Assert.Equal(2L, nestedOpts["retries"]);
        Assert.Equal([true, null], Assert.IsType<List<object?>>(nestedOpts["flags"]));
        AssertNoJsonElement(overrides);
    }

    [Fact]
    public void SerializeAndDeserializeSlotOverrides_RoundTripsPreservingKeysAndValues()
    {
        var original = new Dictionary<string, object?>
        {
            ["coder_model"] = "sonnet", ["max_cycles"] = 3, ["autoMerge"] = false, ["overridePrompt"] = null,
        };
        var roundTripped = ProjectConfigJson.DeserializeSlotOverrides(ProjectConfigJson.SerializeSlotOverrides(original));

        Assert.Equal("sonnet", roundTripped["coder_model"]);
        Assert.Equal(3L, roundTripped["max_cycles"]);
        Assert.Equal(false, roundTripped["autoMerge"]);
        Assert.Null(roundTripped["overridePrompt"]);
    }

    [Fact]
    public void SerializeAndDeserializeSlotOverrides_RoundTripsSpecialCharactersNestedValuesAndEscapes()
    {
        const string tricky = "echo \"quoted\" \\ C:\\temp\\run\n<script>alert(1)</script> 日本語🚀";
        var original = new Dictionary<string, object?>
        {
            ["cmd"] = tricky,
            ["items"] = new List<object?> { "\"a\\b\"", 9L, new Dictionary<string, object?> { ["k"] = "v\\n" } },
        };

        var roundTripped = ProjectConfigJson.DeserializeSlotOverrides(ProjectConfigJson.SerializeSlotOverrides(original));

        Assert.Equal(tricky, roundTripped["cmd"]);
        var items = Assert.IsType<List<object?>>(roundTripped["items"]);
        Assert.Equal("\"a\\b\"", items[0]);
        Assert.Equal(9L, items[1]);
        var inner = Assert.IsType<Dictionary<string, object?>>(items[2]);
        Assert.Equal("v\\n", inner["k"]);
        AssertNoJsonElement(roundTripped);
    }

    [Fact]
    public void DeserializeSlotOverrides_HandlesNumericBoundariesAndDoubleFallback()
    {
        var payload = $"{{\"max\":{long.MaxValue},\"min\":{long.MinValue},\"huge\":1e30}}";
        var overrides = ProjectConfigJson.DeserializeSlotOverrides(payload);

        Assert.Equal(long.MaxValue, overrides["max"]);
        Assert.Equal(long.MinValue, overrides["min"]);
        Assert.Equal(1e30d, overrides["huge"]);
    }

    [Theory]
    [InlineData("[]")]
    [InlineData("[1,2,3]")]
    [InlineData("null")]
    [InlineData("42")]
    [InlineData("\"hello\"")]
    [InlineData("true")]
    [InlineData("false")]
    public void DeserializeSlotOverrides_ThrowsJsonException_WhenPayloadIsNonObject(string nonObjectJson)
    {
        var ex = Assert.Throws<JsonException>(() => ProjectConfigJson.DeserializeSlotOverrides(nonObjectJson));
        Assert.Equal("Expected a JSON object for slot_overrides_json.", ex.Message);
    }

    [Theory]
    [InlineData("{not-json")]
    [InlineData("{")]
    [InlineData("{\"a\":}")]
    public void DeserializeSlotOverrides_ThrowsJsonException_WhenPayloadIsMalformed(string invalidJson)
    {
        Assert.ThrowsAny<JsonException>(() => ProjectConfigJson.DeserializeSlotOverrides(invalidJson));
    }

    [Fact]
    public void SerializeIntakeFilter_ReturnsEmptyObject_WhenNull()
    {
        Assert.Equal("{}", ProjectConfigJson.SerializeIntakeFilter(null));
    }

    [Fact]
    public void SerializeIntakeFilter_EmitsCamelCasePayload()
    {
        var filter = new JiraIntakeFilter
        {
            IssueTypes = ["Story", "Sub-task"], Statuses = ["Ready for Dev"],
            IncludeLabels = ["factory"], ExcludeLabels = ["blocked"],
            ParentEpic = "PROJ-42", IntakeMode = "auto_queue",
        };
        var json = ProjectConfigJson.SerializeIntakeFilter(filter);

        Assert.Contains("\"issueTypes\":[\"Story\",\"Sub-task\"]", json);
        Assert.Contains("\"statuses\":[\"Ready for Dev\"]", json);
        Assert.Contains("\"includeLabels\":[\"factory\"]", json);
        Assert.Contains("\"excludeLabels\":[\"blocked\"]", json);
        Assert.Contains("\"parentEpic\":\"PROJ-42\"", json);
        Assert.Contains("\"intakeMode\":\"auto_queue\"", json);
    }

    [Theory]
    [InlineData(null)]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("{}")]
    [InlineData("  {}  ")]
    [InlineData("{   }")]
    public void DeserializeIntakeFilter_ReturnsDefaults_WhenNullWhitespaceOrEmptyObject(string? rawJson)
    {
        var filter = ProjectConfigJson.DeserializeIntakeFilter(rawJson);

        Assert.Empty(filter.IssueTypes);
        Assert.Empty(filter.Statuses);
        Assert.Empty(filter.IncludeLabels);
        Assert.Empty(filter.ExcludeLabels);
        Assert.Null(filter.ParentEpic);
        Assert.Equal("manual_queue", filter.IntakeMode);
    }

    [Fact]
    public void DeserializeIntakeFilter_ParsesPopulatedCamelCasePayload()
    {
        const string payload = """{"issueTypes":["Story","Sub-task"],"statuses":["Ready","In Triage"],"includeLabels":["ai-ready"],"excludeLabels":["do-not-run"],"parentEpic":"ENG-100","intakeMode":"auto_queue"}""";
        var filter = ProjectConfigJson.DeserializeIntakeFilter(payload);

        Assert.Equal(["Story", "Sub-task"], filter.IssueTypes);
        Assert.Equal(["Ready", "In Triage"], filter.Statuses);
        Assert.Equal(["ai-ready"], filter.IncludeLabels);
        Assert.Equal(["do-not-run"], filter.ExcludeLabels);
        Assert.Equal("ENG-100", filter.ParentEpic);
        Assert.Equal("auto_queue", filter.IntakeMode);
    }

    [Fact]
    public void DeserializeIntakeFilter_ParsesPascalCasePayloadCaseInsensitively()
    {
        const string payload = """{"IssueTypes":["Bug"],"Statuses":["Open"],"IncludeLabels":["p1"],"ExcludeLabels":["wontfix"],"ParentEpic":"OPS-9","IntakeMode":"auto_queue"}""";
        var filter = ProjectConfigJson.DeserializeIntakeFilter(payload);

        Assert.Equal(["Bug"], filter.IssueTypes);
        Assert.Equal(["Open"], filter.Statuses);
        Assert.Equal(["p1"], filter.IncludeLabels);
        Assert.Equal(["wontfix"], filter.ExcludeLabels);
        Assert.Equal("OPS-9", filter.ParentEpic);
        Assert.Equal("auto_queue", filter.IntakeMode);
    }

    [Fact]
    public void SerializeAndDeserializeIntakeFilter_RoundTripsSpecialCharactersAndEscapes()
    {
        var original = new JiraIntakeFilter
        {
            IssueTypes = ["Story \"v2\""], Statuses = ["In\\Review"],
            IncludeLabels = ["a/b\\c", "日本語"], ExcludeLabels = ["<script>alert(1)</script>"],
            ParentEpic = "EPIC-\"42\"\\main", IntakeMode = "auto_queue",
        };

        var roundTripped = ProjectConfigJson.DeserializeIntakeFilter(ProjectConfigJson.SerializeIntakeFilter(original));

        Assert.Equal(original.IssueTypes, roundTripped.IssueTypes);
        Assert.Equal(original.Statuses, roundTripped.Statuses);
        Assert.Equal(original.IncludeLabels, roundTripped.IncludeLabels);
        Assert.Equal(original.ExcludeLabels, roundTripped.ExcludeLabels);
        Assert.Equal(original.ParentEpic, roundTripped.ParentEpic);
        Assert.Equal(original.IntakeMode, roundTripped.IntakeMode);
    }

    [Theory]
    [InlineData("""{"issueTypes":null,"statuses":null,"includeLabels":null,"excludeLabels":null,"intakeMode":"  "}""")]
    [InlineData("""{"issueTypes":null,"statuses":null,"includeLabels":null,"excludeLabels":null,"intakeMode":null}""")]
    [InlineData("""{"issueTypes":null,"statuses":null,"includeLabels":null,"excludeLabels":null,"intakeMode":""}""")]
    public void DeserializeIntakeFilter_NormalizesNullListsAndBlankIntakeMode(string payload)
    {
        var filter = ProjectConfigJson.DeserializeIntakeFilter(payload);

        Assert.Empty(filter.IssueTypes);
        Assert.Empty(filter.Statuses);
        Assert.Empty(filter.IncludeLabels);
        Assert.Empty(filter.ExcludeLabels);
        Assert.Equal("manual_queue", filter.IntakeMode);
    }

    [Fact]
    public void DeserializeIntakeFilter_ThrowsJsonException_WhenPayloadIsNullLiteral()
    {
        var ex = Assert.Throws<JsonException>(() => ProjectConfigJson.DeserializeIntakeFilter("null"));
        Assert.Equal("intake_filter_json deserialized to null.", ex.Message);
    }

    [Theory]
    [InlineData("[]")]
    [InlineData("[\"Story\"]")]
    [InlineData("42")]
    [InlineData("\"manual_queue\"")]
    [InlineData("true")]
    [InlineData("false")]
    [InlineData("{not-json")]
    [InlineData("{\"issueTypes\":\"Story\"}")]
    [InlineData("{\"parentEpic\":123}")]
    public void DeserializeIntakeFilter_ThrowsJsonException_WhenPayloadIsNonObjectMalformedOrTypeConfused(string invalidJson)
    {
        Assert.ThrowsAny<JsonException>(() => ProjectConfigJson.DeserializeIntakeFilter(invalidJson));
    }

    [Fact]
    public void ProjectRow_ToDomain_MapsStatusAndDeserializedConfig()
    {
        var created = new DateTime(2026, 12, 1, 10, 0, 0, DateTimeKind.Utc);
        var updated = new DateTime(2026, 12, 2, 12, 0, 0, DateTimeKind.Utc);
        var row = BuildPopulatedProjectRow(created, updated);

        var project = row.ToDomain();

        Assert.Equal((row.Id, "Factory", "Core orchestrator"), (project.Id, project.Name, project.Description));
        Assert.Equal(ProjectStatus.Archived, project.Status);
        Assert.Equal(("{\"theme\":\"dark\"}", "ENG"), (project.Settings, project.JiraProjectKey));
        Assert.Equal("factory/feature@1", project.DefaultLoopRef);
        Assert.Equal(4L, project.SlotOverrides["max_cycles"]);
        Assert.Equal(["Sub-task"], project.IntakeFilter.IssueTypes);
        Assert.Equal(("ENG-7", "auto_queue"), (project.IntakeFilter.ParentEpic, project.IntakeFilter.IntakeMode));
        Assert.Equal((created, updated), (project.CreatedAt, project.UpdatedAt));
    }

    [Fact]
    public void ProjectRow_ToDomain_UsesDefaults_WhenConfigJsonColumnsAreNull()
    {
        var row = new ProjectRow { Id = Guid.NewGuid(), Name = "EmptyConfig", SlotOverridesJson = null, IntakeFilterJson = null };

        var project = row.ToDomain();

        Assert.Equal(ProjectStatus.Active, project.Status);
        Assert.Null(project.DefaultLoopRef);
        Assert.Empty(project.SlotOverrides);
        Assert.Equal("manual_queue", project.IntakeFilter.IntakeMode);
        Assert.Empty(project.IntakeFilter.IssueTypes);
    }

    [Theory]
    [InlineData("NotAStatus")]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("archived_legacy")]
    public void ProjectRow_ToDomain_ThrowsArgumentException_WhenStatusIsInvalid(string invalidStatus)
    {
        var row = new ProjectRow { Status = invalidStatus };

        Assert.Throws<ArgumentException>(() => row.ToDomain());
    }

    [Theory]
    [InlineData("[]", "{}")]
    [InlineData("null", "{}")]
    [InlineData("{}", "[]")]
    [InlineData("{}", "null")]
    public void ProjectRow_ToDomain_ThrowsJsonException_WhenConfigJsonIsInvalid(string slotJson, string filterJson)
    {
        var row = new ProjectRow { SlotOverridesJson = slotJson, IntakeFilterJson = filterJson };

        Assert.ThrowsAny<JsonException>(() => row.ToDomain());
    }

    [Fact]
    public void Project_DefaultInstance_InitializesTypedConfigDefaults()
    {
        var project = new Project();

        Assert.Null(project.DefaultLoopRef);
        Assert.Empty(project.SlotOverrides);
        Assert.Empty(project.IntakeFilter.IssueTypes);
        Assert.Empty(project.IntakeFilter.Statuses);
        Assert.Empty(project.IntakeFilter.IncludeLabels);
        Assert.Empty(project.IntakeFilter.ExcludeLabels);
        Assert.Null(project.IntakeFilter.ParentEpic);
        Assert.Equal("manual_queue", project.IntakeFilter.IntakeMode);
    }

    private static void AssertNoJsonElement(object? value)
    {
        Assert.IsNotType<JsonElement>(value);
        if (value is Dictionary<string, object?> dict)
        {
            foreach (var entry in dict.Values) AssertNoJsonElement(entry);
        }
        else if (value is List<object?> list)
        {
            foreach (var item in list) AssertNoJsonElement(item);
        }
    }

    private static ProjectRow BuildPopulatedProjectRow(DateTime createdAt, DateTime updatedAt) => new()
    {
        Id = Guid.NewGuid(), Name = "Factory", Description = "Core orchestrator",
        Status = "archived",
        Settings = "{\"theme\":\"dark\"}",
        JiraProjectKey = "ENG", DefaultLoopRef = "factory/feature@1",
        SlotOverridesJson = """{"max_cycles":4}""",
        IntakeFilterJson = """{"issueTypes":["Sub-task"],"parentEpic":"ENG-7","intakeMode":"auto_queue"}""",
        CreatedAt = createdAt, UpdatedAt = updatedAt,
    };
}
