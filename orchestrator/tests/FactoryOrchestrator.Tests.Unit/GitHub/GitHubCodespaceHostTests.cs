using System.Net;
using System.Text;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.GitHub;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

public sealed class GitHubCodespaceHostTests
{
    private const string Pat = "ghp_personal_token_for_codespaces";
    private static readonly Guid RunId = Guid.Parse("0a1b2c3d-1111-2222-3333-444455556666");
    private static readonly DateTimeOffset Expiry = new(2026, 12, 18, 14, 30, 0, TimeSpan.Zero);
    private readonly RecordingHandler _github = new();

    private GitHubCodespaceHost HostWith(string? pat = Pat) => new(
        new HttpClient(_github) { BaseAddress = new Uri("https://api.github.com") },
        new PatOnlyProvider(pat), NullLogger<GitHubCodespaceHost>.Instance);

    private static KeptSandbox Kept(string name = "octo-factory-abc123") => new(name, Expiry);

    [Fact]
    public async Task Release_ChecksTheCodespaceIsThisRunsThenDeletesItWithBearer()
    {
        await HostWith().ReleaseAsync(RunId, Kept());

        Assert.Equal([HttpMethod.Get, HttpMethod.Delete], _github.Requests.Select(r => r.Method));
        var delete = _github.Requests[1];
        Assert.Equal("/user/codespaces/octo-factory-abc123", delete.RequestUri!.AbsolutePath);
        Assert.Equal($"Bearer {Pat}", delete.Headers.Authorization!.ToString());
    }

    [Fact]
    public async Task Http202_IsDeleted()
    {
        var result = await HostWith().ReleaseAsync(RunId, Kept());

        Assert.Equal(SandboxRelease.Deleted, result.Value);
    }

    [Fact]
    public async Task Http404OnDelete_IsNotVisible_BecauseGitHubAnswersItForAnotherAccountsCodespaceToo()
    {
        _github.DeleteStatus = HttpStatusCode.NotFound;

        var result = await HostWith().ReleaseAsync(RunId, Kept());

        Assert.Equal(SandboxRelease.NotVisible, result.Value);
    }

    [Fact]
    public async Task Http404OnLookup_WrongAccountToken_IsNotVisibleAndNothingIsDeleted()
    {
        _github.GetStatus = HttpStatusCode.NotFound;

        var result = await HostWith().ReleaseAsync(RunId, Kept());

        Assert.Equal(SandboxRelease.NotVisible, result.Value);
        Assert.DoesNotContain(_github.Requests, r => r.Method == HttpMethod.Delete);
    }

    [Fact]
    public async Task ACodespaceThatIsNotThisRunsKeptOne_IsRefusedAndNeverDeleted()
    {
        _github.DisplayName = "my-personal-dev-box";

        var result = await HostWith().ReleaseAsync(RunId, Kept());

        Assert.True(result.IsFailure);
        Assert.Contains("not the kept sandbox of run", result.Error);
        Assert.DoesNotContain(_github.Requests, r => r.Method == HttpMethod.Delete);
    }

    [Theory]
    [InlineData("a/b")]
    [InlineData("x?y=1")]
    [InlineData("..")]
    public async Task ANameThatIsNotASafePathSegment_IsRefusedWithoutCallingGitHub(string unsafeName)
    {
        var result = await HostWith().ReleaseAsync(RunId, Kept(unsafeName));

        Assert.True(result.IsFailure);
        Assert.Empty(_github.Requests);
    }

    [Fact]
    public async Task Http401_FailsWithThePermissionHint()
    {
        _github.DeleteStatus = HttpStatusCode.Unauthorized;

        var result = await HostWith().ReleaseAsync(RunId, Kept());

        Assert.Contains("401", result.Error);
        Assert.Contains("codespace scope", result.Error);
    }

    [Fact]
    public async Task Http403_FailsNamingTheStatus()
    {
        _github.DeleteStatus = HttpStatusCode.Forbidden;

        var result = await HostWith().ReleaseAsync(RunId, Kept());

        Assert.True(result.IsFailure);
        Assert.Contains("403", result.Error);
        Assert.Contains("codespace scope", result.Error);
    }

    [Fact]
    public async Task Http200OnDelete_IsDeleted()
    {
        _github.DeleteStatus = HttpStatusCode.OK;

        var result = await HostWith().ReleaseAsync(RunId, Kept());

        Assert.Equal(SandboxRelease.Deleted, result.Value);
    }

    [Fact]
    public async Task NoPersonalToken_FailsWithoutCallingGitHub()
    {
        var result = await HostWith(pat: null).ReleaseAsync(RunId, Kept());

        Assert.True(result.IsFailure);
        Assert.Contains("personal access token", result.Error);
        Assert.Empty(_github.Requests);
    }

    [Fact]
    public async Task AnUnreachableGitHub_FailsWithItsReason()
    {
        _github.Throw = new HttpRequestException("connection refused");

        var result = await HostWith().ReleaseAsync(RunId, Kept());

        Assert.True(result.IsFailure);
        Assert.Contains("connection refused", result.Error);
    }

    [Fact]
    public async Task ATimeout_FailsAsUnreachable()
    {
        _github.Throw = new TaskCanceledException("timed out");

        var result = await HostWith().ReleaseAsync(RunId, Kept());

        Assert.True(result.IsFailure);
        Assert.Contains("could not be reached", result.Error);
    }

    private sealed class PatOnlyProvider(string? pat) : IGitHubAppTokenProvider
    {
        public Task<string> GetInstallationTokenAsync(CancellationToken ct = default) =>
            throw new InvalidOperationException("release must use the personal token, not the App installation token");

        public string? ResolvePatToken() => pat;
    }

    private sealed class RecordingHandler : HttpMessageHandler
    {
        public HttpStatusCode GetStatus { get; set; } = HttpStatusCode.OK;
        public HttpStatusCode DeleteStatus { get; set; } = HttpStatusCode.Accepted;
        public string DisplayName { get; set; } = KeptSandboxRules.MarkerFor(RunId, Expiry);
        public Exception? Throw { get; set; }
        public List<HttpRequestMessage> Requests { get; } = [];

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            Requests.Add(request);
            if (Throw is not null) throw Throw;
            return Task.FromResult(request.Method == HttpMethod.Get ? Lookup() : new HttpResponseMessage(DeleteStatus));
        }

        private HttpResponseMessage Lookup() => new(GetStatus)
        {
            Content = new StringContent($$"""{"display_name":"{{DisplayName}}"}""", Encoding.UTF8, "application/json"),
        };
    }
}
