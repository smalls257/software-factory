namespace FactoryOrchestrator.Core.Models;

/// <summary>Metadata for a running agent Docker container.</summary>
/// <param name="CreatedAt">
/// Exact container creation instant (from `docker ps --format {{.CreatedAt}}`), used by
/// <c>AgentContainerStalenessSweeper</c> to compute age. <see cref="RunningFor"/> is docker's
/// human-readable relative string ("27 hours ago") and is not reliably parseable back to a
/// precise duration -- keep both rather than derive one from the other. Null when docker's raw
/// timestamp could not be parsed (format varies across docker versions/locales) -- the sweeper
/// must spare, never reclaim, a container whose age it cannot determine.
/// </param>
/// <param name="RawCreatedAt">
/// The unparsed `{{.CreatedAt}}` string, kept so an unparseable date can still be logged for
/// operator diagnosis instead of silently vanishing.
/// </param>
public record AgentContainerInfo(
    string Id, string Name, string Role, string Status, string RunningFor,
    DateTimeOffset? CreatedAt, string RawCreatedAt);
