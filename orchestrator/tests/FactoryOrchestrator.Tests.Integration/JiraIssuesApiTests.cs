using System.Net;
using System.Net.Http.Json;
using System.Text.Json;

namespace FactoryOrchestrator.Tests.Integration;

[Collection("Integration")]
public class JiraIssuesApiTests(OrchestratorFixture fixture) : IClassFixture<OrchestratorFixture>
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();

    record JiraIssueDto(string Key, string Summary);

    private async Task<Guid> CreateProjectWithJiraAsync(string jiraKey = "PROJ")
    {
        var resp = await _client.PostAsJsonAsync("/api/projects", new
        {
            name = $"JiraIssues-{Guid.NewGuid():N}",
            description = "test",
            jiraProjectKey = jiraKey,
            repo = new { repo = "owner/repo", repoUrl = "https://github.com/owner/repo", techStack = ".NET 9" },
        });
        resp.EnsureSuccessStatusCode();
        var doc = JsonDocument.Parse(await resp.Content.ReadAsStringAsync());
        return Guid.Parse(doc.RootElement.GetProperty("id").GetString()!);
    }

    [Fact]
    public async Task Get_ReturnsIssues_ForProjectWithJiraKey()
    {
        var projectId = await CreateProjectWithJiraAsync("PROJ");

        var resp = await _client.GetAsync($"/api/projects/{projectId}/jira-issues");

        Assert.Equal(HttpStatusCode.OK, resp.StatusCode);
        var issues = (await resp.Content.ReadFromJsonAsync<List<JiraIssueDto>>(TestJson.Options))!;
        Assert.Equal(2, issues.Count);
        Assert.Contains(issues, i => i.Key == "PROJ-1");
        Assert.Contains(issues, i => i.Key == "PROJ-2");
    }

    [Fact]
    public async Task Get_Returns404_WhenProjectDoesNotExist()
    {
        var resp = await _client.GetAsync($"/api/projects/{Guid.NewGuid()}/jira-issues");
        Assert.Equal(HttpStatusCode.NotFound, resp.StatusCode);
    }
}
