using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Infrastructure.Jira;

    public sealed class JiraRestClient(
    HttpClient http,
    IJiraAuthProvider auth,
    ILogger<JiraRestClient> logger) : IJiraClient
{
    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
    };

    public async Task<string> CreateIssueAsync(string projectKey, string summary,
        string description, string issueType, string? epicKey = null,
        CancellationToken ct = default)
    {
        var fields = BuildCreateFields(projectKey, summary, description, issueType, epicKey);
        var response = await SendAsync(HttpMethod.Post, "/rest/api/3/issue", new { fields }, ct);
        var doc = JsonDocument.Parse(response);
        return doc.RootElement.GetProperty("key").GetString()!;
    }

    public async Task AddCommentAsync(string issueKey, string body,
        CancellationToken ct = default)
    {
        await SendAsync(HttpMethod.Post,
            $"/rest/api/3/issue/{issueKey}/comment",
            new { body = BuildAdfDescription(body) }, ct);
    }

    public async Task LinkPrAsync(string issueKey, string prUrl,
        CancellationToken ct = default)
    {
        await SendAsync(HttpMethod.Post,
            $"/rest/api/3/issue/{issueKey}/remotelink",
            new
            {
                @object = new
                {
                    url = prUrl,
                    title = "Pull Request",
                    icon = new { url16x16 = "https://github.com/favicon.ico" }
                }
            }, ct);
    }

    public async Task<JiraIssue> GetIssueAsync(string issueKey,
        CancellationToken ct = default)
    {
        var json = await SendAsync(HttpMethod.Get,
            $"/rest/api/3/issue/{issueKey}?fields=summary,description,status,issuetype,labels,parent",
            null, ct);
        return DeserializeIssue(json);
    }

    public async Task<IReadOnlyList<JiraIssue>> SearchProjectIssuesAsync(string projectKey,
        CancellationToken ct = default)
    {
        var jql = Uri.EscapeDataString($"project = {projectKey} ORDER BY created DESC");
        var json = await SendAsync(HttpMethod.Get,
            $"/rest/api/3/search/jql?jql={jql}&fields=summary,description,status,issuetype,labels,parent&maxResults=100",
            null, ct);
        return DeserializeSearchResults(json);
    }

    public async Task<IReadOnlyList<JiraIssue>> SearchIssuesAsync(string jql,
        CancellationToken ct = default)
    {
        var encoded = Uri.EscapeDataString(jql);
        var json = await SendAsync(HttpMethod.Get,
            $"/rest/api/3/search/jql?jql={encoded}&fields=summary,description,status,issuetype,labels,parent&maxResults=50",
            null, ct);
        return DeserializeSearchResults(json);
    }

    private static IReadOnlyList<JiraIssue> DeserializeSearchResults(string json)
    {
        var doc = JsonDocument.Parse(json);
        var issues = doc.RootElement.GetProperty("issues");
        return issues.EnumerateArray()
            .Select(el => DeserializeIssue(el.GetRawText()))
            .ToList();
    }

    private async Task<string> SendAsync(HttpMethod method, string path,
        object? body, CancellationToken ct)
    {
        logger.LogDebug("Jira {Method} {Path}", method, path);

        var request = BuildRequest(method, path, body);
        var token = await auth.GetTokenAsync(ct);
        request.Headers.Authorization = new AuthenticationHeaderValue("Basic", token);

        var response = await http.SendAsync(request, ct);
        var content = await response.Content.ReadAsStringAsync(ct);

        if (!response.IsSuccessStatusCode)
            throw new HttpRequestException(
                $"Jira {method} {path} → {(int)response.StatusCode}: {content[..Math.Min(300, content.Length)]}",
                null, response.StatusCode);

        return content;
    }

    private HttpRequestMessage BuildRequest(HttpMethod method, string path, object? body)
    {
        var request = new HttpRequestMessage(method, path);
        if (body is not null)
            request.Content = new StringContent(
                JsonSerializer.Serialize(body, JsonOpts), Encoding.UTF8, "application/json");
        return request;
    }

    private static Dictionary<string, object> BuildCreateFields(string projectKey,
        string summary, string description, string issueType, string? epicKey)
    {
        var fields = new Dictionary<string, object>
        {
            ["project"] = new { key = projectKey },
            ["summary"] = summary,
            ["description"] = BuildAdfDescription(description),
            ["issuetype"] = new { name = issueType },
        };
        if (epicKey is not null)
            fields["parent"] = new { key = epicKey };
        return fields;
    }

    private static JiraIssue DeserializeIssue(string json)
    {
        var doc = JsonDocument.Parse(json);
        var root = doc.RootElement;
        var fields = root.GetProperty("fields");

        return new JiraIssue(
            Key: root.GetProperty("key").GetString()!,
            Summary: fields.GetProperty("summary").GetString() ?? "",
            Description: ExtractPlainText(fields),
            Status: fields.GetProperty("status").GetProperty("name").GetString() ?? "",
            IssueType: fields.GetProperty("issuetype").GetProperty("name").GetString() ?? "",
            EpicKey: fields.TryGetProperty("parent", out var parent)
                ? parent.GetProperty("key").GetString() : null,
            Labels: fields.TryGetProperty("labels", out var labels)
                ? labels.EnumerateArray().Select(l => l.GetString()!).ToList()
                : []);
    }

    private static object BuildAdfDescription(string text) => new
    {
        type = "doc",
        version = 1,
        content = new[] { new { type = "paragraph", content = new[] { new { type = "text", text } } } }
    };

    private static string ExtractPlainText(JsonElement fields)
    {
        if (!fields.TryGetProperty("description", out var desc) ||
            desc.ValueKind == JsonValueKind.Null)
            return "";
        if (!desc.TryGetProperty("content", out var content))
            return "";

        var sb = new StringBuilder();
        foreach (var block in content.EnumerateArray())
        {
            if (!block.TryGetProperty("content", out var inlines)) continue;
            foreach (var inline in inlines.EnumerateArray())
            {
                if (inline.TryGetProperty("text", out var t))
                    sb.Append(t.GetString());
            }
            sb.AppendLine();
        }
        return sb.ToString().Trim();
    }
}
