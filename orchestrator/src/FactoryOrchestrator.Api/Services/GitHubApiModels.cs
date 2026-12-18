using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Api.Services;

// ── Response models ────────────────────────────────────────────────────────────

public record RepoTreeResponse(List<RepoTreeDir> Dirs, List<string> AgentsMdPaths);
public record RepoTreeDir(string Path, bool HasAgentsMd);
public record RepoFileContent(string Path, string Content, string Sha);
public record ArtifactPrResult(string PrUrl, string Branch, string Path);
public record IssueRef(int Number, string Url);

internal record GitHubTreeApiResponse(
    [property: JsonPropertyName("tree")] List<GitHubTreeNode> Tree,
    [property: JsonPropertyName("truncated")] bool Truncated);

internal record GitHubTreeNode(
    [property: JsonPropertyName("path")] string Path,
    [property: JsonPropertyName("type")] string Type,
    [property: JsonPropertyName("sha")] string Sha);

internal record GitHubFileApiResponse(
    [property: JsonPropertyName("content")] string Content,
    [property: JsonPropertyName("sha")] string Sha);

internal record GitHubReviewCommentApiResponse(
    [property: JsonPropertyName("path")] string Path,
    [property: JsonPropertyName("line")] int? Line,
    [property: JsonPropertyName("original_line")] int? OriginalLine,
    [property: JsonPropertyName("body")] string Body,
    [property: JsonPropertyName("author_association")] string? AuthorAssociation = null);

internal record GitHubPrApiResponse(
    [property: JsonPropertyName("title")] string Title,
    [property: JsonPropertyName("additions")] int Additions,
    [property: JsonPropertyName("deletions")] int Deletions,
    [property: JsonPropertyName("changed_files")] int ChangedFiles,
    [property: JsonPropertyName("head")] GitHubPrHeadApiResponse Head);

internal record GitHubPrHeadApiResponse([property: JsonPropertyName("ref")] string Ref);

