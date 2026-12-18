using System.Net;
using System.Net.Http.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Integration;

/// An agent's plan arrives as parallel calls that know nothing of each other. The order still has to hold.
[Collection("Integration")]
public class TaskPlanningTests(OrchestratorFixture fixture) : IClassFixture<OrchestratorFixture>
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();

    private record Created(Guid Id);

    private async Task<Guid> NewProjectAsync()
    {
        var projects = fixture.GetService<IProjectRepository>();
        var project = await projects.CreateAsync(new Project { Name = $"plan-{Guid.NewGuid():N}" });
        foreach (var repo in new[] { "o/api", "o/web" })
            await projects.AddRepoAsync(new ProjectRepo { ProjectId = project.Id, Repo = repo, RepoUrl = $"https://example.test/{repo}.git" });
        return project.Id;
    }

    private Task<HttpResponseMessage> PostAsync(Guid projectId, string repo, int issue, string ordering = "AfterOpenRepoTasks") =>
        _client.PostAsJsonAsync("/api/tasks", new
        {
            description = "d", repo, loopRef = "build_feature@2", projectId, githubIssueNumber = issue, hold = true, ordering,
        });

    private async Task<Guid[]> DependenciesAsync(Guid taskId) =>
        (await fixture.GetService<ITaskDependencyGraph>().GetDependenciesAsync(taskId)).Select(t => t.Id).ToArray();

    [Fact]
    public async Task ParallelTasksInOneRepo_FormASingleChain()
    {
        var projectId = await NewProjectAsync();

        var responses = await Task.WhenAll(Enumerable.Range(1, 8).Select(issue => PostAsync(projectId, "o/api", issue)));

        Assert.All(responses, r => Assert.Equal(HttpStatusCode.Created, r.StatusCode));
        var ids = await Task.WhenAll(responses.Select(async r => (await r.Content.ReadFromJsonAsync<Created>(TestJson.Options))!.Id));
        var links = await Task.WhenAll(ids.Select(DependenciesAsync));
        Assert.Single(links, l => l.Length == 0);
        Assert.Equal(7, links.SelectMany(l => l).Distinct().Count());
    }

    [Fact]
    public async Task ParallelTasksForOneIssue_LeaveExactlyOne_AndTheRefusalNamesIt()
    {
        var projectId = await NewProjectAsync();

        var responses = await Task.WhenAll(Enumerable.Range(1, 6).Select(_ => PostAsync(projectId, "o/web", 1)));

        var winner = (await Assert.Single(responses, r => r.IsSuccessStatusCode).Content.ReadFromJsonAsync<Created>(TestJson.Options))!;
        foreach (var refused in responses.Where(r => !r.IsSuccessStatusCode))
        {
            Assert.Equal(HttpStatusCode.Conflict, refused.StatusCode);
            Assert.Contains(winner.Id.ToString(), await refused.Content.ReadAsStringAsync());
        }
        (await _client.DeleteAsync($"/api/tasks/{winner.Id}")).EnsureSuccessStatusCode();
        Assert.Equal(HttpStatusCode.Created, (await PostAsync(projectId, "o/web", 1)).StatusCode);
    }

    [Fact]
    public async Task OtherRepos_OtherProjects_AndIndependentTasks_AreNotLinked()
    {
        var projectId = await NewProjectAsync();
        await PostAsync(projectId, "o/api", 1);

        foreach (var response in new[]
        {
            await PostAsync(projectId, "o/web", 1),
            await PostAsync(await NewProjectAsync(), "o/api", 1),
            await PostAsync(projectId, "o/api", 2, ordering: "Independent"),
        })
            Assert.Empty(await DependenciesAsync((await response.Content.ReadFromJsonAsync<Created>(TestJson.Options))!.Id));
    }
}
