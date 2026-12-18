using System.Net;
using System.Security.Cryptography;
using System.Text;
using FactoryOrchestrator.Infrastructure.GitHub;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

// The orchestrator's GitHub identity comes from its environment only. A Studio-set override was
// plaintext in the database and swapped identity at runtime (F-08), so the provider no longer
// has a runtime override at all.
public sealed class GitHubAuthEnvModeTests
{
    private static string GeneratePemKey()
    {
        using var rsa = RSA.Create(2048);
        var b64 = Convert.ToBase64String(rsa.ExportPkcs8PrivateKey());
        var sb = new StringBuilder("-----BEGIN PRIVATE KEY-----\n");
        for (var i = 0; i < b64.Length; i += 64)
            sb.AppendLine(b64.Substring(i, Math.Min(64, b64.Length - i)));
        return sb.AppendLine("-----END PRIVATE KEY-----").ToString();
    }

    private sealed class AppTokenHandler : HttpMessageHandler
    {
        public int Calls { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken ct)
        {
            Calls++;
            var body = $$"""{"token":"ghs_app_mint_{{Calls}}","expires_at":"2099-01-01T00:00:00Z"}""";
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK)
            {
                Content = new StringContent(body, Encoding.UTF8, "application/json"),
            });
        }
    }

    private static GitHubAppTokenProvider CreateProvider(Dictionary<string, string?> env, HttpMessageHandler? handler = null) =>
        new(new HttpClient(handler ?? new AppTokenHandler()) { BaseAddress = new Uri("https://api.github.com") },
            NullLogger<GitHubAppTokenProvider>.Instance, key => env.GetValueOrDefault(key));

    [Fact]
    public async Task AppMode_FromEnv_MintsAndCachesAnInstallationToken()
    {
        var handler = new AppTokenHandler();
        var sut = CreateProvider(new()
        {
            ["GITHUB_AUTH_MODE"] = "app", ["GITHUB_APP_ID"] = "12345",
            ["GITHUB_APP_INSTALLATION_ID"] = "67890", ["GITHUB_APP_PRIVATE_KEY"] = GeneratePemKey(),
            ["GITHUB_TOKEN"] = "ghp_env_pat",
        }, handler);

        Assert.Equal("app", sut.GetAuthMode());
        Assert.Equal("ghs_app_mint_1", await sut.GetInstallationTokenAsync());
        Assert.Equal("ghs_app_mint_1", await sut.GetInstallationTokenAsync());
        Assert.Equal(1, handler.Calls);
    }

    [Fact]
    public async Task PatMode_FromEnv_UsesTheEnvPat()
    {
        var sut = CreateProvider(new() { ["GITHUB_AUTH_MODE"] = "pat", ["GITHUB_TOKEN"] = "ghp_env_pat" });

        Assert.Equal("pat", sut.GetAuthMode());
        Assert.Equal("ghp_env_pat", await sut.GetInstallationTokenAsync());
    }

    [Fact]
    public async Task GhTokenFallback_WorksWhenGitHubTokenIsUnsetOrPlaceholder()
    {
        var unsetPrimary = CreateProvider(new() { ["GITHUB_AUTH_MODE"] = "pat", ["GH_TOKEN"] = "gho_from_gh_auth_login" });
        Assert.Equal("gho_from_gh_auth_login", await unsetPrimary.GetInstallationTokenAsync());

        var placeholderPrimary = CreateProvider(new()
        {
            ["GITHUB_AUTH_MODE"] = "auto",
            ["GITHUB_TOKEN"] = "ghp_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
            ["GH_TOKEN"] = "gho_fallback_token",
        });
        Assert.Equal("pat", placeholderPrimary.GetAuthMode());
        Assert.Equal("gho_fallback_token", await placeholderPrimary.GetInstallationTokenAsync());
    }

    [Fact]
    public async Task AutoMode_WhenAppIdSetWithoutPemFile_FallsBackCleanlyToPat()
    {
        var sut = CreateProvider(new()
        {
            ["GITHUB_AUTH_MODE"] = "auto", ["GITHUB_APP_ID"] = "12345", ["GITHUB_APP_INSTALLATION_ID"] = "67890",
            ["GITHUB_APP_PRIVATE_KEY_PATH"] = "/nonexistent/dev-laptop/github-app.pem", ["GH_TOKEN"] = "gho_laptop_pat",
        });

        Assert.False(sut.HasAppCredentials);
        Assert.Equal("pat", sut.GetAuthMode());
        Assert.Equal("gho_laptop_pat", await sut.GetInstallationTokenAsync());
    }

    [Fact]
    public async Task AutoMode_WhenPemFileExistsOnDisk_PrefersAppOverPat()
    {
        var pemPath = Path.Combine(Path.GetTempPath(), $"sf-test-{Guid.NewGuid():N}.pem");
        await File.WriteAllTextAsync(pemPath, GeneratePemKey());
        try
        {
            var sut = CreateProvider(new()
            {
                ["GITHUB_AUTH_MODE"] = "auto", ["GITHUB_APP_ID"] = "12345", ["GITHUB_APP_INSTALLATION_ID"] = "67890",
                ["GITHUB_APP_PRIVATE_KEY_PATH"] = pemPath, ["GITHUB_TOKEN"] = "ghp_unused_pat",
            });
            Assert.Equal("app", sut.GetAuthMode());
            Assert.Equal("ghs_app_mint_1", await sut.GetInstallationTokenAsync());
        }
        finally { File.Delete(pemPath); }
    }

    [Fact]
    public void TheProvider_HasNoRuntimeOverrideSurface()
    {
        var members = typeof(IGitHubAppTokenProviderSurface).GetMembers().Select(m => m.Name);

        Assert.DoesNotContain("ConfigureRuntimeOverride", members);
        Assert.DoesNotContain("get_HasCustomPat", members);
    }

    private interface IGitHubAppTokenProviderSurface : FactoryOrchestrator.Core.Interfaces.IGitHubAppTokenProvider;
}
