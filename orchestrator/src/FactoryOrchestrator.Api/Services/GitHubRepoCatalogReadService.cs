using System.Text.Json;
using System.Text.Json.Serialization;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// Lists what a repository actually contains (workflow files, branches) so the UI can offer real
/// choices instead of free-text fields prefilled with another project's values.
/// </summary>
public static class GitHubRepoCatalogReadService
{
    public static async Task<IReadOnlyList<GitHubWorkflowDto>> ListWorkflowsAsync(
        GitHubService github, string repo, CancellationToken ct)
    {
        var doc = await github.SendApiAsync<JsonElement>(
            HttpMethod.Get, $"/repos/{repo}/actions/workflows?per_page=100", null, ct);
        return ReadArray(doc, "workflows").Select(ToWorkflowDto).ToList();
    }

    public static async Task<IReadOnlyList<GitHubBranchDto>> ListBranchesAsync(
        GitHubService github, string repo, CancellationToken ct)
    {
        var items = await github.SendApiAsync<List<JsonElement>>(
            HttpMethod.Get, $"/repos/{repo}/branches?per_page=100", null, ct);
        return items.Select(el => new GitHubBranchDto(Str(el, "name") ?? "")).ToList();
    }

    // The dispatch endpoint accepts the file name, not the full ".github/workflows/x.yml" path.
    private static GitHubWorkflowDto ToWorkflowDto(JsonElement el)
    {
        var path = Str(el, "path") ?? "";
        return new GitHubWorkflowDto(Str(el, "name") ?? "", path, Path.GetFileName(path), Str(el, "state") ?? "");
    }

    private static IEnumerable<JsonElement> ReadArray(JsonElement el, string prop) =>
        el.TryGetProperty(prop, out var arr) && arr.ValueKind == JsonValueKind.Array ? arr.EnumerateArray() : [];

    private static string? Str(JsonElement el, string prop) =>
        el.TryGetProperty(prop, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;
}

public sealed record GitHubWorkflowDto(
    [property: JsonPropertyName("name")] string Name, [property: JsonPropertyName("path")] string Path,
    [property: JsonPropertyName("file")] string File, [property: JsonPropertyName("state")] string State);

public sealed record GitHubBranchDto([property: JsonPropertyName("name")] string Name);
