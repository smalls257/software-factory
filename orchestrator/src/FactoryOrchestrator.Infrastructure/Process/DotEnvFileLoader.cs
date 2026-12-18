using System.Diagnostics;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

public static class DotEnvFileLoader
{
    public static void LoadInto(ProcessStartInfo psi, string directory)
    {
        var path = Path.Combine(directory, ".env");
        if (!File.Exists(path)) return;
        foreach (var (key, val) in Parse(path))
            psi.EnvironmentVariables[key] = val;
    }

    public static IReadOnlyDictionary<string, string> Parse(string path)
    {
        var vars = new Dictionary<string, string>();
        foreach (var line in File.ReadAllLines(path))
        {
            var (key, val) = ParseLine(line);
            if (key is not null) vars[key] = val!;
        }
        return vars;
    }

    private static (string? key, string? val) ParseLine(string line)
    {
        var trimmed = line.Trim();
        if (trimmed.StartsWith('#') || !trimmed.Contains('=')) return (null, null);
        var idx = trimmed.IndexOf('=');
        var key = trimmed[..idx].Trim();
        var val = trimmed[(idx + 1)..].Trim().Trim('"');
        return string.IsNullOrEmpty(key) || string.IsNullOrEmpty(val) ? (null, null) : (key, val);
    }
}
