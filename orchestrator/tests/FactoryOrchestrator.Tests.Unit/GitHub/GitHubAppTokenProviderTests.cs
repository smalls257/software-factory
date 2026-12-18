using System.IdentityModel.Tokens.Jwt;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using FactoryOrchestrator.Infrastructure.GitHub;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.GitHub;

public class GitHubAppTokenProviderTests
{
    private static string GeneratePemKey()
    {
        using var rsa = RSA.Create(2048);
        var pkcs8 = rsa.ExportPkcs8PrivateKey();
        var b64 = Convert.ToBase64String(pkcs8);
        var sb = new StringBuilder();
        sb.AppendLine("-----BEGIN PRIVATE KEY-----");
        for (var i = 0; i < b64.Length; i += 64)
            sb.AppendLine(b64.Substring(i, Math.Min(64, b64.Length - i)));
        sb.AppendLine("-----END PRIVATE KEY-----");
        return sb.ToString();
    }

    private sealed class CountingHandler : HttpMessageHandler
    {
        public int Calls { get; private set; }
        public string? LastBearerJwt { get; private set; }
        public HttpStatusCode StatusCode { get; set; } = HttpStatusCode.OK;
        public string ResponseBody { get; set; } =
            "{\"token\":\"ghs_install_abc\",\"expires_at\":\"2099-01-01T00:00:00Z\"}";

        protected override Task<HttpResponseMessage> SendAsync(
            HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Calls++;
            LastBearerJwt = request.Headers.Authorization?.Parameter;
            return Task.FromResult(new HttpResponseMessage(StatusCode)
            {
                Content = new StringContent(ResponseBody),
            });
        }
    }

    private static void ClearAmbientPatAndModeEnv()
    {
        Environment.SetEnvironmentVariable("GITHUB_AUTH_MODE", null);
        Environment.SetEnvironmentVariable("GITHUB_TOKEN", null);
        Environment.SetEnvironmentVariable("GH_TOKEN", null);
    }

    private static GitHubAppTokenProvider Build(CountingHandler handler, string pem)
    {
        ClearAmbientPatAndModeEnv();
        Environment.SetEnvironmentVariable("GITHUB_APP_ID", "12345");
        Environment.SetEnvironmentVariable("GITHUB_APP_INSTALLATION_ID", "67890");
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY", pem);
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY_PATH", null);
        var http = new HttpClient(handler) { BaseAddress = new Uri("https://api.github.com") };
        return new GitHubAppTokenProvider(http, NullLogger<GitHubAppTokenProvider>.Instance);
    }

    [Fact]
    public async Task First_call_mints_token_second_call_uses_cache()
    {
        var pem = GeneratePemKey();
        var handler = new CountingHandler();
        var sut = Build(handler, pem);

        var t1 = await sut.GetInstallationTokenAsync();
        var t2 = await sut.GetInstallationTokenAsync();

        Assert.Equal("ghs_install_abc", t1);
        Assert.Equal("ghs_install_abc", t2);
        Assert.Equal(1, handler.Calls);
    }

    [Fact]
    public async Task Missing_app_id_throws()
    {
        ClearAmbientPatAndModeEnv();
        Environment.SetEnvironmentVariable("GITHUB_APP_ID", null);
        Environment.SetEnvironmentVariable("GITHUB_APP_INSTALLATION_ID", "67890");
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY", GeneratePemKey());
        var sut = new GitHubAppTokenProvider(
            new HttpClient(new CountingHandler()) { BaseAddress = new Uri("https://api.github.com") },
            NullLogger<GitHubAppTokenProvider>.Instance);

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(
            () => sut.GetInstallationTokenAsync());
        Assert.Contains("GITHUB_APP_ID", ex.Message);
    }

    [Fact]
    public async Task Missing_private_key_throws()
    {
        ClearAmbientPatAndModeEnv();
        Environment.SetEnvironmentVariable("GITHUB_APP_ID", "12345");
        Environment.SetEnvironmentVariable("GITHUB_APP_INSTALLATION_ID", "67890");
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY", null);
        Environment.SetEnvironmentVariable("GITHUB_APP_PRIVATE_KEY_PATH", null);
        var sut = new GitHubAppTokenProvider(
            new HttpClient(new CountingHandler()) { BaseAddress = new Uri("https://api.github.com") },
            NullLogger<GitHubAppTokenProvider>.Instance);

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(
            () => sut.GetInstallationTokenAsync());
        Assert.Contains("GITHUB_APP_PRIVATE_KEY", ex.Message);
    }

    [Fact]
    public async Task Minted_jwt_carries_iat_iss_exp_nbf_claims()
    {
        // GitHub rejects App JWTs missing 'iat' with 401 Missing 'issued at' claim.
        // Decode the outbound bearer token locally so contract drift fails here, not at GitHub.
        var pem = GeneratePemKey();
        var handler = new CountingHandler();
        var sut = Build(handler, pem);

        await sut.GetInstallationTokenAsync();

        Assert.NotNull(handler.LastBearerJwt);
        var jwt = new JwtSecurityTokenHandler().ReadJwtToken(handler.LastBearerJwt);
        Assert.Equal("12345", jwt.Issuer);
        Assert.Contains(jwt.Claims, c => c.Type == "iat");
        Assert.Contains(jwt.Claims, c => c.Type == "exp");
        Assert.Contains(jwt.Claims, c => c.Type == "nbf");

        var iat = long.Parse(jwt.Claims.Single(c => c.Type == "iat").Value);
        var exp = long.Parse(jwt.Claims.Single(c => c.Type == "exp").Value);
        var nowUnix = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
        Assert.InRange(iat, nowUnix - 120, nowUnix + 5);
        Assert.InRange(exp - iat, 60, 600);  // GitHub caps app JWT lifetime at 10 minutes
    }

    [Fact]
    public async Task Non_success_response_throws_with_status_and_body()
    {
        var pem = GeneratePemKey();
        var handler = new CountingHandler
        {
            StatusCode = HttpStatusCode.Unauthorized,
            ResponseBody = "{\"message\":\"Bad credentials\"}",
        };
        var sut = Build(handler, pem);

        var ex = await Assert.ThrowsAsync<InvalidOperationException>(
            () => sut.GetInstallationTokenAsync());
        Assert.Contains("401", ex.Message);
        Assert.Contains("Bad credentials", ex.Message);
    }
}
