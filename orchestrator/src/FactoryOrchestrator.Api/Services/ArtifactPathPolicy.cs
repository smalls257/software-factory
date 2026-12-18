using System.Text.RegularExpressions;
using CSharpFunctionalExtensions;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// Pure allowlist policy for repository paths writable through Calm Studio's
/// "Publish + Open Git PR" endpoint (Buffer &amp; Shield — blocks path traversal
/// and arbitrary code/config injection outside catalog artifact directories).
/// Covers every artifact path consumed by context-service git_sync_parsers.py.
/// </summary>
public static partial class ArtifactPathPolicy
{
    [GeneratedRegex(@"^\.?[a-zA-Z0-9][a-zA-Z0-9._\-]*$")]
    private static partial Regex SafeSegmentRegex();

    public static Result<string> Validate(string? rawPath)
    {
        if (string.IsNullOrWhiteSpace(rawPath))
            return Result.Failure<string>("artifact path is required");

        var trimmed = rawPath.Trim();
        if (trimmed.StartsWith('/') || trimmed.Contains('\\') || trimmed.Contains('\0'))
            return Result.Failure<string>("artifact path must be a relative POSIX repo path");

        var segments = trimmed.Split('/');
        if (segments.Any(s => string.IsNullOrEmpty(s) || s is "." or ".." || !SafeSegmentRegex().IsMatch(s)))
            return Result.Failure<string>("artifact path contains invalid or traversal segments");

        var normalized = string.Join('/', segments);
        return IsAllowlisted(segments)
            ? Result.Success(normalized)
            : Result.Failure<string>(
                $"path '{normalized}' is not in the artifact PR allowlist " +
                "(AGENTS.md, **/AGENTS.md, loops/*.{py,json}, agents/*.json, factory/catalog_nodes/*.py, " +
                "skills/*/SKILL.md, .agents/skills/*/SKILL.md, prompts/*.md, .mcp.json, mcps/*.json, " +
                "factory-plugin.json, .claude-plugin/plugin.json, plugins/*/plugin.json)");
    }

    private static bool IsAllowlisted(string[] segments) => segments switch
    {
        ["AGENTS.md"] => true,
        [.., "AGENTS.md"] => !segments[0].Equals(".github", StringComparison.OrdinalIgnoreCase),
        [".mcp.json"] => true,
        ["mcps", var file] => HasStemAndExtension(file, ".json"),
        ["factory-plugin.json"] => true,
        [".claude-plugin", "plugin.json"] => true,
        ["plugins", var dir, "plugin.json"] => !dir.StartsWith('.'),
        ["loops", var file] => HasStemAndExtension(file, ".py") || HasStemAndExtension(file, ".json"),
        ["agents", var file] => HasStemAndExtension(file, ".json"),
        ["factory", "catalog_nodes", var file] => HasStemAndExtension(file, ".py"),
        ["skills", var dir, "SKILL.md"] => !dir.StartsWith('.'),
        [".agents", "skills", var dir, "SKILL.md"] => !dir.StartsWith('.'),
        ["prompts", var file] => HasStemAndExtension(file, ".md"),
        _ => false,
    };

    private static bool HasStemAndExtension(string fileName, string extension) =>
        !fileName.StartsWith('.') &&
        fileName.Length > extension.Length &&
        fileName.EndsWith(extension, StringComparison.Ordinal);
}
