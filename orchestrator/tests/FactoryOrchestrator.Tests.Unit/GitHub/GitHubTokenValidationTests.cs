using System.Net;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.GitHub;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

/// <summary>
/// The validator reports why GitHub refuses a token (expired, revoked, unreachable) and remembers a
/// verdict briefly; nothing in the orchestrator vends or switches tokens any more.
/// </summary>
public sealed class GitHubTokenValidationTests
{
    private const string Pat = "ghp_developer_personal_token_123456";

    private sealed class StubValidator(GitHubTokenCheck answer) : IGitHubTokenValidator
    {
        public List<string> Asked { get; } = [];

        public Task<GitHubTokenCheck> CheckAsync(string token, CancellationToken ct = default)
        {
            Asked.Add(token);
            return Task.FromResult(answer);
        }
    }

    private sealed class ScriptedHandler(Func<HttpRequestMessage, HttpResponseMessage> reply) : HttpMessageHandler
    {
        public int Calls { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            Calls++;
            return Task.FromResult(reply(request));
        }
    }

    private static GitHubTokenValidator HttpValidator(ScriptedHandler handler) =>
        new(new HttpClient(handler) { BaseAddress = new Uri("https://api.github.com") });

    [Fact]
    public async Task A_token_GitHub_accepts_is_valid_and_names_its_owner()
    {
        var handler = new ScriptedHandler(_ => new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent("""{"login":"octo-dev"}""") });

        var check = await HttpValidator(handler).CheckAsync(Pat);

        Assert.Equal(GitHubTokenOutcome.Valid, check.Outcome);
        Assert.Equal("octo-dev", check.Login);
    }

    [Fact]
    public async Task A_401_says_the_token_was_rejected_as_expired_or_revoked()
    {
        var handler = new ScriptedHandler(_ => new HttpResponseMessage(HttpStatusCode.Unauthorized));

        var check = await HttpValidator(handler).CheckAsync(Pat);

        Assert.Equal(GitHubTokenOutcome.Rejected, check.Outcome);
        Assert.Equal("the token was rejected by GitHub: expired or revoked", check.Problem);
    }

    [Fact]
    public async Task A_network_failure_is_unreachable_not_valid()
    {
        var handler = new ScriptedHandler(_ => throw new HttpRequestException("connection refused"));

        var check = await HttpValidator(handler).CheckAsync(Pat);

        Assert.Equal(GitHubTokenOutcome.Unreachable, check.Outcome);
        Assert.Contains("connection refused", check.Problem);
    }

    [Fact]
    public async Task A_verdict_is_cached_briefly_so_GitHub_is_not_called_on_every_request()
    {
        var handler = new ScriptedHandler(_ => new HttpResponseMessage(HttpStatusCode.Unauthorized));
        var clock = new FakeTime();
        var sut = new CachingGitHubTokenValidator(HttpValidator(handler), clock);

        await sut.CheckAsync(Pat);
        await sut.CheckAsync(Pat);
        Assert.Equal(1, handler.Calls);

        clock.Advance(CachingGitHubTokenValidator.VerdictLifetime + TimeSpan.FromSeconds(1));
        await sut.CheckAsync(Pat);
        Assert.Equal(2, handler.Calls);
    }

    [Fact]
    public async Task An_unreachable_verdict_is_never_cached_so_the_next_request_retries()
    {
        var handler = new ScriptedHandler(_ => throw new HttpRequestException("timeout"));
        var sut = new CachingGitHubTokenValidator(HttpValidator(handler), new FakeTime());

        await sut.CheckAsync(Pat);
        await sut.CheckAsync(Pat);

        Assert.Equal(2, handler.Calls);
    }

    private sealed class FakeTime : TimeProvider
    {
        private DateTimeOffset _now = new(2026, 12, 14, 12, 0, 0, TimeSpan.Zero);
        public override DateTimeOffset GetUtcNow() => _now;
        public void Advance(TimeSpan by) => _now += by;
    }
}
