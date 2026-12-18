using System.Diagnostics;
using System.Globalization;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Infrastructure.ProcessBuilders;

/// <summary>
/// Lists, counts and removes the agent containers this stack launched. Every removal is resolved
/// through the labeled listing first, so a caller-supplied name can never reach a container the
/// factory did not create on the shared daemon (F-22).
/// </summary>
public sealed class AgentContainerDocker(string stackLabel, Func<string[], string>? dockerRunner = null)
{
    private const string ListFormat =
        "{{.ID}}\t{{.Names}}\t{{.Label \"factory.role\"}}\t{{.Status}}\t{{.RunningFor}}\t{{.CreatedAt}}";

    private readonly Func<string[], string> _docker = dockerRunner ?? RunDocker;

    // Both filters are required: the agent label alone would also match the other stack's
    // containers on the shared daemon (see ITerminalSessionFactory.StackLabel).
    public string[] BuildListArgs(string format) =>
    [
        "ps",
        "--filter", $"label={ITerminalSessionFactory.ContainerLabel}",
        "--filter", $"label={stackLabel}",
        "--format", format,
    ];

    public int CountRunning()
    {
        try
        {
            return _docker(BuildListArgs("{{.ID}}")).Split('\n', StringSplitOptions.RemoveEmptyEntries).Length;
        }
        catch { return 0; }
    }

    public IEnumerable<AgentContainerInfo> List()
    {
        var output = _docker(BuildListArgs(ListFormat));
        foreach (var line in output.Split('\n', StringSplitOptions.RemoveEmptyEntries))
        {
            var parts = line.Split('\t');
            if (parts.Length < 6) continue;
            var createdAt = TryParseDockerCreatedAt(parts[5], out var parsed) ? parsed : (DateTimeOffset?)null;
            yield return new AgentContainerInfo(parts[0], parts[1], parts[2], parts[3], parts[4], createdAt, parts[5]);
        }
    }

    public AgentContainerKillResult Kill(string nameOrId)
    {
        try
        {
            var owned = FindOwned(nameOrId);
            if (owned is null) return AgentContainerKillResult.NotOwned;
            // The resolved ID, never the caller's text, reaches docker: a name that looks like a
            // flag or another container cannot change what is removed.
            _docker(["rm", "-f", owned.Id]);
            return AgentContainerKillResult.Removed;
        }
        catch { return AgentContainerKillResult.DockerUnavailable; }
    }

    private AgentContainerInfo? FindOwned(string nameOrId)
    {
        if (string.IsNullOrWhiteSpace(nameOrId)) return null;
        return List().FirstOrDefault(c => c.Name == nameOrId || IsSameContainerId(c.Id, nameOrId));
    }

    // `docker ps` prints the 12-character short ID; callers may hold the full 64-character one.
    private static bool IsSameContainerId(string listedId, string candidate) =>
        listedId.Length >= 12 && candidate.StartsWith(listedId, StringComparison.Ordinal);

    // `docker ps --format {{.CreatedAt}}` emits "2024-01-15 10:30:00 -0700 PDT" -- date, time,
    // numeric offset, then a zone abbreviation .NET's parser doesn't recognize. Only the first
    // three tokens are needed for an exact instant, so the zone name is dropped. Docker's format
    // has drifted across versions/locales before, so a second, looser pass is tried before giving
    // up -- and giving up must never throw: the caller (the container-reclaim sweep) treats an
    // unparseable date as "don't touch this container", not as a fatal error for the whole batch.
    private static bool TryParseDockerCreatedAt(string raw, out DateTimeOffset createdAt)
    {
        var tokens = raw.Split(' ', StringSplitOptions.RemoveEmptyEntries);
        var parseable = string.Join(' ', tokens.Take(3));

        if (DateTimeOffset.TryParseExact(
                parseable, "yyyy-MM-dd HH:mm:ss zzz", CultureInfo.InvariantCulture, DateTimeStyles.None, out createdAt))
            return true;

        return DateTimeOffset.TryParse(
            raw, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out createdAt);
    }

    private static string RunDocker(string[] args)
    {
        var psi = new ProcessStartInfo("docker")
        {
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
        };
        foreach (var a in args) psi.ArgumentList.Add(a);
        using var proc = Process.Start(psi)!;
        var stdout = proc.StandardOutput.ReadToEnd();
        proc.WaitForExit();
        return stdout.Trim();
    }
}
