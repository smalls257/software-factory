using System.Net;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Jira;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;
using NSubstitute;

namespace FactoryOrchestrator.Tests.Unit.Jira;

public sealed class JiraRestClientTests
{
    private readonly IJiraAuthProvider _auth = Substitute.For<IJiraAuthProvider>();
    private readonly JiraOptions _jiraOpts = new() { BaseUrl = "https://test.atlassian.net", ProjectKey = "PROJ" };

    public JiraRestClientTests()
    {
        _auth.GetTokenAsync(Arg.Any<CancellationToken>()).Returns("dGVzdA==");
    }

    [Fact]
    public async Task CreateIssueAsync_sends_correct_payload_and_returns_key()
    {
        HttpRequestMessage? captured = null;
        var handler = new StubHandler(req =>
        {
            captured = req;
            return new HttpResponseMessage(HttpStatusCode.Created)
            {
                Content = new StringContent("""{"key":"PROJ-42"}""")
            };
        });
        var client = BuildClient(handler);

        var key = await client.CreateIssueAsync("PROJ", "Fix login", "The login page is broken", "Story");

        Assert.Equal("PROJ-42", key);
        Assert.NotNull(captured);
        Assert.Equal(HttpMethod.Post, captured!.Method);
        Assert.Contains("/rest/api/3/issue", captured.RequestUri!.PathAndQuery);

        var body = await captured.Content!.ReadAsStringAsync();
        var doc = JsonDocument.Parse(body);
        Assert.Equal("Fix login", doc.RootElement.GetProperty("fields").GetProperty("summary").GetString());
    }

    [Fact]
    public async Task GetIssueAsync_404_throwsWithNotFoundStatusCode()
    {
        var client = BuildClient(new StubHandler(_ => new HttpResponseMessage(HttpStatusCode.NotFound)
        {
            Content = new StringContent("""{"errorMessages":["Issue does not exist"]}"""),
        }));

        var ex = await Assert.ThrowsAsync<HttpRequestException>(() => client.GetIssueAsync("PROJ-404"));

        Assert.Equal(HttpStatusCode.NotFound, ex.StatusCode);
    }

    [Fact]
    public async Task GetIssueAsync_deserializes_response()
    {
        var handler = new StubHandler(_ => new HttpResponseMessage(HttpStatusCode.OK)
        {
            Content = new StringContent("""
            {
                "key": "PROJ-1",
                "fields": {
                    "summary": "Login fix",
                    "description": { "content": [{ "content": [{ "text": "Fix the login" }] }] },
                    "status": { "name": "In Progress" },
                    "issuetype": { "name": "Story" },
                    "labels": ["urgent"],
                    "parent": { "key": "PROJ-100" }
                }
            }
            """)
        });
        var client = BuildClient(handler);

        var issue = await client.GetIssueAsync("PROJ-1");

        Assert.Equal("PROJ-1", issue.Key);
        Assert.Equal("Login fix", issue.Summary);
        Assert.Equal("In Progress", issue.Status);
        Assert.Equal("Story", issue.IssueType);
        Assert.Contains("urgent", issue.Labels);
        Assert.Equal("PROJ-100", issue.EpicKey);
        Assert.Equal("Fix the login", issue.Description);
    }

    [Fact]
    public async Task SearchIssues_EscapesJqlAndDeserializes()
    {
        HttpRequestMessage? captured = null;
        var handler = new StubHandler(req =>
        {
            captured = req;
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(
                    """{"issues":[{"key":"PROJ-1","fields":{"summary":"S","status":{"name":"Done"},"issuetype":{"name":"Story"}}}]}""")
            };
        });
        var client = BuildClient(handler);

        var results = await client.SearchIssuesAsync("project = PROJ AND summary ~ \"hello\"");

        Assert.Single(results);
        Assert.Equal("PROJ-1", results[0].Key);
        Assert.Contains("jql=", captured!.RequestUri!.Query);
    }

    [Fact]
    public async Task AddCommentAsync_posts_to_comment_endpoint()
    {
        HttpRequestMessage? captured = null;
        var handler = new StubHandler(req =>
        {
            captured = req;
            return new HttpResponseMessage(HttpStatusCode.Created)
            {
                Content = new StringContent("{}")
            };
        });
        var client = BuildClient(handler);

        await client.AddCommentAsync("PROJ-1", "Run started");

        Assert.NotNull(captured);
        Assert.Equal(HttpMethod.Post, captured!.Method);
        Assert.Contains("/rest/api/3/issue/PROJ-1/comment", captured.RequestUri!.PathAndQuery);
    }

    [Fact]
    public async Task LinkPrAsync_posts_remote_link()
    {
        HttpRequestMessage? captured = null;
        var handler = new StubHandler(req =>
        {
            captured = req;
            return new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent("{}")
            };
        });
        var client = BuildClient(handler);

        await client.LinkPrAsync("PROJ-1", "https://github.com/org/repo/pull/42");

        Assert.NotNull(captured);
        Assert.Equal(HttpMethod.Post, captured!.Method);
        Assert.Contains("/rest/api/3/issue/PROJ-1/remotelink", captured.RequestUri!.PathAndQuery);
        var body = await captured.Content!.ReadAsStringAsync();
        Assert.Contains("https://github.com/org/repo/pull/42", body);
    }

    [Fact]
    public async Task SendAsync_throws_HttpRequestException_on_error_response()
    {
        var handler = new StubHandler(_ => new HttpResponseMessage(HttpStatusCode.Unauthorized)
        {
            Content = new StringContent("Unauthorized")
        });
        var client = BuildClient(handler);

        await Assert.ThrowsAsync<HttpRequestException>(() =>
            client.GetIssueAsync("PROJ-1"));
    }

    private JiraRestClient BuildClient(HttpMessageHandler handler)
    {
        var httpClient = new HttpClient(handler) { BaseAddress = new Uri(_jiraOpts.BaseUrl) };
        return new JiraRestClient(httpClient, _auth, NullLogger<JiraRestClient>.Instance);
    }

    private sealed class StubHandler(Func<HttpRequestMessage, HttpResponseMessage> respond) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request, CancellationToken ct) =>
            Task.FromResult(respond(request));
    }
}
