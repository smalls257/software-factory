using System.Net;
using System.Text;
using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

/// <summary>A GitHub refusal must reach the UI as what it is: a missing permission, not our server failing.</summary>
public class GitHubPermissionRefusalTests
{
    private const string RefusalBody = """{"message":"Resource not accessible by integration"}""";

    private sealed class CannedGitHub(HttpStatusCode status, string? permissionsHeader, Action<HttpResponseMessage>? decorate = null, string body = RefusalBody) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            var response = new HttpResponseMessage(status)
            {
                Content = new StringContent(body, Encoding.UTF8, "application/json"),
            };
            if (permissionsHeader is not null)
                response.Headers.Add("X-Accepted-GitHub-Permissions", permissionsHeader);
            decorate?.Invoke(response);
            return Task.FromResult(response);
        }
    }

    private sealed class FixedTokenProvider : IGitHubAppTokenProvider
    {
        public Task<string> GetInstallationTokenAsync(CancellationToken ct = default) => Task.FromResult("ghs_test");
        public string Mode => "app";
    }

    private static GitHubController ControllerWhereGitHubAnswers(
        HttpStatusCode status, string? permissionsHeader = null, Action<HttpResponseMessage>? decorate = null, string body = RefusalBody)
    {
        var http = new HttpClient(new CannedGitHub(status, permissionsHeader, decorate, body)) { BaseAddress = new Uri("https://api.github.com") };
        var service = new GitHubService(NullLogger<GitHubService>.Instance, new FixedTokenProvider(), http, () => "app");
        return new GitHubController(service, NullLogger<GitHubController>.Instance);
    }

    private static async Task<ObjectResult> ListDeployments(GitHubController controller) =>
        Assert.IsAssignableFrom<ObjectResult>(await controller.ListDeployments("acme", "todo"));

    [Fact]
    public async Task Forbidden_WithPermissionHeader_IsReportedAs403NamingThePermission()
    {
        var result = await ListDeployments(ControllerWhereGitHubAnswers(HttpStatusCode.Forbidden, "deployments=read"));

        Assert.Equal(403, result.StatusCode);
        Assert.Equal("github_permission_missing", Field(result, "reason"));
        Assert.Equal("deployments=read", Field(result, "permission"));
        Assert.Contains("deployments=read", (string)Field(result, "error")!);
    }

    [Fact]
    public async Task Forbidden_WithoutPermissionHeader_IsStill403WithNullPermission()
    {
        var result = await ListDeployments(ControllerWhereGitHubAnswers(HttpStatusCode.Forbidden));

        Assert.Equal(403, result.StatusCode);
        Assert.Equal("github_permission_missing", Field(result, "reason"));
        Assert.Null(Field(result, "permission"));
    }

    [Fact]
    public async Task Forbidden_WithRetryAfter_IsRateLimitedNotPermission()
    {
        var controller = ControllerWhereGitHubAnswers(HttpStatusCode.Forbidden, "deployments=read",
            r => r.Headers.RetryAfter = new System.Net.Http.Headers.RetryConditionHeaderValue(TimeSpan.FromSeconds(42)));

        var result = await ListDeployments(controller);

        Assert.Equal(429, result.StatusCode);
        Assert.Equal("github_rate_limited", Field(result, "reason"));
        Assert.Equal(42, Field(result, "retry_after_seconds"));
    }

    [Fact]
    public async Task Forbidden_WithRateLimitRemainingZero_IsRateLimitedWithUnknownRetry()
    {
        var controller = ControllerWhereGitHubAnswers(HttpStatusCode.Forbidden,
            decorate: r => r.Headers.Add("X-RateLimit-Remaining", "0"));

        var result = await ListDeployments(controller);

        Assert.Equal(429, result.StatusCode);
        Assert.Null(Field(result, "retry_after_seconds"));
    }

    [Fact]
    public async Task Forbidden_WithRateLimitBodyMessage_IsRateLimited()
    {
        var controller = ControllerWhereGitHubAnswers(HttpStatusCode.Forbidden,
            body: """{"message":"You have exceeded a secondary rate limit."}""");

        Assert.Equal(429, (await ListDeployments(controller)).StatusCode);
    }

    [Fact]
    public async Task NotFound_IsReportedAs404()
    {
        var result = await ListDeployments(ControllerWhereGitHubAnswers(HttpStatusCode.NotFound));

        Assert.Equal(404, result.StatusCode);
    }

    [Theory]
    [InlineData(HttpStatusCode.InternalServerError)]
    [InlineData(HttpStatusCode.BadGateway)]
    [InlineData(HttpStatusCode.UnprocessableEntity)]
    public async Task OtherGitHubFailures_StayBadGateway(HttpStatusCode status)
    {
        var result = await ListDeployments(ControllerWhereGitHubAnswers(status));

        Assert.Equal(502, result.StatusCode);
        Assert.Null(Field(result, "reason"));
    }

    [Fact]
    public async Task ApiClient_ThrowsWithStatusAndPermissionFromHeader()
    {
        var http = new HttpClient(new CannedGitHub(HttpStatusCode.Forbidden, "deployments=read")) { BaseAddress = new Uri("https://api.github.com") };
        var client = new GitHubApiClient(new FixedTokenProvider(), http);

        var ex = await Assert.ThrowsAsync<GitHubApiException>(() =>
            client.SendNoContentApiAsync(HttpMethod.Get, "/repos/acme/todo/deployments"));

        Assert.Equal(HttpStatusCode.Forbidden, ex.StatusCode);
        Assert.Equal("deployments=read", ex.RequiredPermission);
    }

    private static object? Field(ObjectResult result, string name) =>
        result.Value!.GetType().GetProperty(name)?.GetValue(result.Value);
}
