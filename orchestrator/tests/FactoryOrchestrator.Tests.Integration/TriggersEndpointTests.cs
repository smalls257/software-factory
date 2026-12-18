using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text;
using System.Text.Json;

namespace FactoryOrchestrator.Tests.Integration;

[Collection("Integration")]
public class TriggersEndpointTests(OrchestratorFixture fixture) : IClassFixture<OrchestratorFixture>
{
    private readonly HttpClient _client = fixture.CreateAuthenticatedClient();

    private async Task<(Guid ProjectId, string Repo)> CreateProjectWithRepoAsync()
    {
        var repo = $"test-org/repo-{Guid.NewGuid():N}"[..24];
        var projectResp = await _client.PostAsJsonAsync("/api/projects", new { name = "Trigger Test Project", description = "triggers" });
        projectResp.EnsureSuccessStatusCode();
        var projectId = (await projectResp.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetGuid();
        (await _client.PostAsJsonAsync($"/api/projects/{projectId}/repos", new { repo })).EnsureSuccessStatusCode();
        return (projectId, repo);
    }

    private Task<HttpResponseMessage> PostRawAsync(string url, string json) =>
        _client.PostAsync(url, new StringContent(json, Encoding.UTF8, new MediaTypeHeaderValue("application/json")));

    private static string CreateBody(string repo, string firing, string bindings, string name = "on-merge") =>
        $$"""{"name":"{{name}}","loop_ref":"sf-acceptance@4","repo":"{{repo}}","bindings":{{bindings}},"firing":{{firing}},"approval":"before_start","concurrency":"serialize"}""";

    private const string ShaFromEvent = """{"sha":{"kind":"from_event","field":"commit_sha"}}""";

    [Fact]
    public async Task Create_ThenList_ShowsTheTriggerWithItsTypedFiring()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var created = await PostRawAsync($"/api/projects/{projectId}/triggers",
            CreateBody(repo, """{"kind":"branch_merge","branch":"main"}""", ShaFromEvent));
        Assert.Equal(HttpStatusCode.Created, created.StatusCode);

        var list = await _client.GetFromJsonAsync<JsonElement>($"/api/projects/{projectId}/triggers");
        var item = Assert.Single(list.EnumerateArray());
        Assert.Equal("branch_merge", item.GetProperty("trigger").GetProperty("firing").GetProperty("kind").GetString());
        Assert.Equal(JsonValueKind.False, item.GetProperty("update_available").ValueKind);
    }

    [Fact]
    public async Task Create_WithFiringKindAfterItsSiblingProperties_Is201()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var created = await PostRawAsync($"/api/projects/{projectId}/triggers",
            CreateBody(repo, """{"branch":"main","kind":"branch_merge"}""", ShaFromEvent));
        Assert.Equal(HttpStatusCode.Created, created.StatusCode);
    }

    [Fact]
    public async Task Create_WithAnUnboundRequiredParam_Is422NamingIt()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var response = await PostRawAsync($"/api/projects/{projectId}/triggers",
            CreateBody(repo, """{"kind":"manual"}""", "{}"));
        Assert.Equal(HttpStatusCode.UnprocessableEntity, response.StatusCode);
        var body = await response.Content.ReadFromJsonAsync<JsonElement>();
        Assert.Equal("binding_invalid", body.GetProperty("error").GetString());
        Assert.Contains("sha", body.GetProperty("detail").GetString());
    }

    // Spec §6: PATCH takes any subset of the patchable fields and keeps the rest.
    [Fact]
    public async Task Patch_WithOnlyALoopRef_Is200AndKeepsEveryOtherField()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var created = await PostRawAsync($"/api/projects/{projectId}/triggers",
            CreateBody(repo, """{"kind":"branch_merge","branch":"main"}""", ShaFromEvent));
        var before = await created.Content.ReadFromJsonAsync<JsonElement>();

        var patched = await PatchRawAsync($"/api/triggers/{before.GetProperty("id").GetGuid()}", """{"loop_ref":"sf-acceptance@4"}""");
        Assert.Equal(HttpStatusCode.OK, patched.StatusCode);
        var after = await patched.Content.ReadFromJsonAsync<JsonElement>();
        Assert.Equal(before.GetRawText(), after.GetRawText());
    }

    [Fact]
    public async Task Patch_WithOnlyConcurrency_ChangesOnlyConcurrency()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var created = await PostRawAsync($"/api/projects/{projectId}/triggers",
            CreateBody(repo, """{"kind":"branch_merge","branch":"main"}""", ShaFromEvent));
        var id = (await created.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetGuid();

        var patched = await PatchRawAsync($"/api/triggers/{id}", """{"concurrency":"allow_parallel"}""");
        Assert.Equal(HttpStatusCode.OK, patched.StatusCode);
        var after = await patched.Content.ReadFromJsonAsync<JsonElement>();
        Assert.Equal("allow_parallel", after.GetProperty("concurrency").GetString());
        Assert.Equal("before_start", after.GetProperty("approval").GetString());
        Assert.Equal("main", after.GetProperty("firing").GetProperty("branch").GetString());
    }

    [Fact]
    public async Task Patch_WithAnUnknownApprovalToken_Is422()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var created = await PostRawAsync($"/api/projects/{projectId}/triggers", CreateBody(repo, """{"kind":"manual"}""", ShaFromEvent));
        var id = (await created.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetGuid();
        var patched = await PatchRawAsync($"/api/triggers/{id}", """{"approval":"sometimes"}""");
        Assert.Equal(HttpStatusCode.UnprocessableEntity, patched.StatusCode);
        // m5: only the token the caller sent is quoted back -- not an empty concurrency it never sent.
        var detail = (await patched.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("detail").GetString();
        Assert.Equal("approval must be none|before_start (got 'sometimes')", detail);
    }

    // m5: an empty PATCH changes nothing, so it writes nothing -- not even updated_at -- and
    // answers with the Trigger as stored.
    [Fact]
    public async Task Patch_WithNoFields_Is200WithTheStoredTriggerAndWritesNothing()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var created = await PostRawAsync($"/api/projects/{projectId}/triggers", CreateBody(repo, """{"kind":"manual"}""", ShaFromEvent));
        var before = await created.Content.ReadFromJsonAsync<JsonElement>();
        var id = before.GetProperty("id").GetGuid();
        var updatedAtBefore = await UpdatedAtAsync(id);

        var patched = await PatchRawAsync($"/api/triggers/{id}", "{}");

        Assert.Equal(HttpStatusCode.OK, patched.StatusCode);
        Assert.Equal(before.GetRawText(), (await patched.Content.ReadFromJsonAsync<JsonElement>()).GetRawText());
        Assert.Equal(updatedAtBefore, await UpdatedAtAsync(id));
    }

    private async Task<DateTime> UpdatedAtAsync(Guid triggerId)
    {
        return (await fixture.GetService<FactoryOrchestrator.Core.Interfaces.ITriggerRepository>().GetAsync(triggerId)).Value.UpdatedAt;
    }

    private Task<HttpResponseMessage> PatchRawAsync(string url, string json) =>
        _client.PatchAsync(url, new StringContent(json, Encoding.UTF8, new MediaTypeHeaderValue("application/json")));

    [Fact]
    public async Task Fire_ManualTriggerWithoutEventFields_Is422AndRecordsTheRejection()
    {
        var (projectId, repo) = await CreateProjectWithRepoAsync();
        var created = await PostRawAsync($"/api/projects/{projectId}/triggers", CreateBody(repo, """{"kind":"manual"}""", ShaFromEvent));
        var triggerId = (await created.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("id").GetGuid();

        var fired = await PostRawAsync($"/api/triggers/{triggerId}/fire", "{}");
        Assert.Equal(HttpStatusCode.UnprocessableEntity, fired.StatusCode);
        Assert.Equal("missing_event_field", (await fired.Content.ReadFromJsonAsync<JsonElement>()).GetProperty("error").GetString());

        var firings = await _client.GetFromJsonAsync<JsonElement>($"/api/triggers/{triggerId}/firings");
        var row = Assert.Single(firings.EnumerateArray());
        Assert.Equal("rejected_payload", row.GetProperty("outcome").GetString());
    }
}
