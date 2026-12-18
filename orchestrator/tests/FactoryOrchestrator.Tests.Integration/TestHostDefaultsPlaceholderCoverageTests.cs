using System.Text.Json;
using Microsoft.AspNetCore.Hosting;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Guards against the exact defect tracker #86 found: <c>TestHostDefaults
/// .ApplyPlaceholders()</c> hand-enumerates the <c>__SET_*__</c> placeholders that
/// appsettings.Development.json ships with, and the enumeration silently drifted out of
/// sync with the config file (the "Jira:Email" key was added to the config but never
/// added to the override list, so every Development-environment integration test tripped
/// Program.cs's startup placeholder guard). Rather than trust the hand-maintained list to
/// stay correct, this test derives the expected key set from the live config file each run
/// — if a new placeholder is added to appsettings.Development.json without a matching
/// UseSetting call, this fails immediately instead of 115 unrelated tests failing with an
/// identical, uninformative exception.
/// </summary>
public class TestHostDefaultsPlaceholderCoverageTests
{
    [Fact]
    public void ApplyPlaceholders_overrides_every_placeholder_appsettings_Development_ships_with()
    {
        var placeholderKeys = ReadPlaceholderKeys();
        Assert.NotEmpty(placeholderKeys); // sanity check the discovery mechanism itself works

        var builder = new WebHostBuilder();
        builder.ApplyPlaceholders();

        var uncoveredKeys = placeholderKeys
            .Where(key => IsStillPlaceholder(builder.GetSetting(key)))
            .ToList();

        Assert.True(uncoveredKeys.Count == 0,
            "appsettings.Development.json ships __SET_*__ placeholders that " +
            "TestHostDefaults.ApplyPlaceholders() does not override, so the integration " +
            "host will trip Program.cs's startup guard: " + string.Join(", ", uncoveredKeys));
    }

    private static bool IsStillPlaceholder(string? value) =>
        value is null || (value.StartsWith("__SET_") && value.EndsWith("__"));

    private static List<string> ReadPlaceholderKeys()
    {
        var path = Path.Combine(AppContext.BaseDirectory, "appsettings.Development.json");
        using var document = JsonDocument.Parse(File.ReadAllText(path));

        var placeholderKeys = new List<string>();
        CollectPlaceholderKeys(document.RootElement, prefix: null, placeholderKeys);
        return placeholderKeys;
    }

    private static void CollectPlaceholderKeys(JsonElement element, string? prefix, List<string> placeholderKeys)
    {
        foreach (var property in element.EnumerateObject())
        {
            var key = prefix is null ? property.Name : $"{prefix}:{property.Name}";
            if (property.Value.ValueKind == JsonValueKind.Object)
            {
                CollectPlaceholderKeys(property.Value, key, placeholderKeys);
            }
            else if (property.Value.ValueKind == JsonValueKind.String)
            {
                var value = property.Value.GetString()!;
                if (value.StartsWith("__SET_") && value.EndsWith("__"))
                    placeholderKeys.Add(key);
            }
        }
    }
}
