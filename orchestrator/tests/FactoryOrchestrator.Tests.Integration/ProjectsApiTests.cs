using System.Net;
using System.Net.Http.Json;

namespace FactoryOrchestrator.Tests.Integration;

[Collection("Integration")]
public class ProjectsApiTests(OrchestratorFixture fixture)
    : IClassFixture<OrchestratorFixture>
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();

    // ── Record types ──────────────────────────────────────────────────────────

    record ProjectResponse(Guid Id, string Name, string Description, string Status, List<RepoResponse> Repos, List<GoalResponse> Goals);
    record RepoResponse(string Repo, string? TechStack, string? RepoUrl, string? Conventions);
    record GoalResponse(Guid Id, string Description, string Status, string? CompletedAt);

    // ── Helpers ───────────────────────────────────────────────────────────────

    private async Task<ProjectResponse> CreateProjectAsync(string name = "Test Project", string description = "desc")
    {
        var resp = await _client.PostAsJsonAsync("/api/projects", new { name, description });
        resp.EnsureSuccessStatusCode();
        return (await resp.Content.ReadFromJsonAsync<ProjectResponse>(TestJson.Options))!;
    }

    // ── Tests ─────────────────────────────────────────────────────────────────

    [Fact]
    public async Task CreateProject_Returns201_WithProjectData()
    {
        var response = await _client.PostAsJsonAsync("/api/projects", new { name = "Test Project", description = "desc" });

        Assert.Equal(HttpStatusCode.Created, response.StatusCode);

        var project = (await response.Content.ReadFromJsonAsync<ProjectResponse>(TestJson.Options))!;
        Assert.NotEqual(Guid.Empty, project.Id);
        Assert.Equal("Test Project", project.Name);
        Assert.Equal("Active", project.Status);
    }

    [Fact]
    public async Task GetProject_Returns404_WhenNotFound()
    {
        var response = await _client.GetAsync($"/api/projects/{Guid.NewGuid()}");

        Assert.Equal(HttpStatusCode.NotFound, response.StatusCode);
    }

    [Fact]
    public async Task GetProject_Returns200_WithReposAndGoals()
    {
        var created = await CreateProjectAsync();

        var response = await _client.GetAsync($"/api/projects/{created.Id}");

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);

        var project = (await response.Content.ReadFromJsonAsync<ProjectResponse>(TestJson.Options))!;
        Assert.NotNull(project.Repos);
        Assert.Empty(project.Repos);
        Assert.NotNull(project.Goals);
        Assert.Empty(project.Goals);
    }

    [Fact]
    public async Task AddRepo_Returns200_AndRepoAppearsInProject()
    {
        var created = await CreateProjectAsync();

        var repoResponse = await _client.PostAsJsonAsync(
            $"/api/projects/{created.Id}/repos",
            new { repo = "owner/repo", techStack = ".NET 9" });

        Assert.Equal(HttpStatusCode.NoContent, repoResponse.StatusCode);

        var project = (await _client.GetAsync($"/api/projects/{created.Id}"))
            .EnsureSuccessStatusCode();
        var projectData = (await project.Content.ReadFromJsonAsync<ProjectResponse>(TestJson.Options))!;

        Assert.Contains(projectData.Repos, r => r.Repo == "owner/repo" && r.TechStack == ".NET 9");
    }

    [Fact]
    public async Task AddGoal_Returns200_AndGoalAppearsInProject()
    {
        var created = await CreateProjectAsync();

        var goalResponse = await _client.PostAsJsonAsync(
            $"/api/projects/{created.Id}/goals",
            new { description = "Add OAuth" });

        Assert.Equal(HttpStatusCode.Created, goalResponse.StatusCode);

        var project = (await _client.GetAsync($"/api/projects/{created.Id}"))
            .EnsureSuccessStatusCode();
        var projectData = (await project.Content.ReadFromJsonAsync<ProjectResponse>(TestJson.Options))!;

        var goal = Assert.Single(projectData.Goals, g => g.Description == "Add OAuth");
        Assert.Equal("Active", goal.Status);
    }

    [Fact]
    public async Task UpdateGoal_Returns204_AndGoalStatusChanges()
    {
        var created = await CreateProjectAsync();

        var goalResp = await _client.PostAsJsonAsync(
            $"/api/projects/{created.Id}/goals",
            new { description = "Add OAuth" });
        goalResp.EnsureSuccessStatusCode();
        var goalData = (await goalResp.Content.ReadFromJsonAsync<GoalResponse>(TestJson.Options))!;

        var updateResponse = await _client.PutAsJsonAsync(
            $"/api/projects/{created.Id}/goals/{goalData.Id}",
            new { status = "Completed" });

        Assert.Equal(HttpStatusCode.NoContent, updateResponse.StatusCode);

        var project = (await _client.GetAsync($"/api/projects/{created.Id}"))
            .EnsureSuccessStatusCode();
        var projectData = (await project.Content.ReadFromJsonAsync<ProjectResponse>(TestJson.Options))!;

        var updatedGoal = Assert.Single(projectData.Goals, g => g.Id == goalData.Id);
        Assert.Equal("Completed", updatedGoal.Status);
    }

    [Fact]
    public async Task PostProjects_AcceptsRepoAndJiraKey()
    {
        var resp = await _client.PostAsJsonAsync("/api/projects", new
        {
            name = $"Jira-{Guid.NewGuid():N}",
            description = "test",
            jiraProjectKey = "MYPROJ",
            repo = new { repo = "owner/my-repo", repoUrl = "https://github.com/owner/my-repo", techStack = ".NET 9" },
        });

        Assert.Equal(HttpStatusCode.Created, resp.StatusCode);

        var project = (await resp.Content.ReadFromJsonAsync<ProjectResponse>(TestJson.Options))!;
        Assert.Contains(project.Repos, r => r.Repo == "owner/my-repo");
    }

    [Fact]
    public async Task PostProjects_IgnoresRetiredIntakeSurface()
    {
        // Older clients still send intakeSurface; create must not reject it.
        var resp = await _client.PostAsJsonAsync("/api/projects", new
        {
            name = $"test-{Guid.NewGuid():N}",
            description = "",
            intakeSurface = "Guided",
        });

        Assert.Equal(HttpStatusCode.Created, resp.StatusCode);
    }

    [Fact]
    public async Task Post_WithoutJiraOrRepo_Returns201()
    {
        var resp = await _client.PostAsJsonAsync("/api/projects", new
        {
            name = $"test-{Guid.NewGuid():N}",
            description = "",
            jiraProjectKey = (string?)null,
            repo = (object?)null
        });

        Assert.Equal(HttpStatusCode.Created, resp.StatusCode);
    }
}
