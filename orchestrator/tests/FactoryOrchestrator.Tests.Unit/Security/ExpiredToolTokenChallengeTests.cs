using System.Text.Encodings.Web;
using FactoryOrchestrator.Api.Security;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Http;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Security;

/// <summary>A long-lived helper session whose token lapsed must be told so, not left with a bare 401 (Black Box).</summary>
public class ExpiredToolTokenChallengeTests
{
    private static async Task<DefaultHttpContext> Challenge(string? reason)
    {
        var http = new DefaultHttpContext();
        http.Response.Body = new MemoryStream();
        if (reason is not null) http.Items[AuthFailure.ItemKey] = reason;
        var handler = new ApiKeyAuthenticationHandler(new FixedOptions(), NullLoggerFactory.Instance, UrlEncoder.Default, new NobodyIdentity());
        await handler.InitializeAsync(new AuthenticationScheme(ApiKeyAuthenticationOptions.Scheme, null, typeof(ApiKeyAuthenticationHandler)), http);
        await handler.ChallengeAsync(null);
        return http;
    }

    [Fact]
    public async Task AnExpiredToolToken_GetsA401ThatSaysSo()
    {
        var http = await Challenge(AuthFailure.ToolTokenExpired);

        Assert.Equal(401, http.Response.StatusCode);
        Assert.Equal("tool token expired", http.Response.Headers[AuthFailure.HeaderName].ToString());
        http.Response.Body.Position = 0;
        Assert.Contains("tool token expired", await new StreamReader(http.Response.Body).ReadToEndAsync());
    }

    [Fact]
    public async Task AnyOtherRefusal_StaysAPlain401WithNoReasonHeader()
    {
        var http = await Challenge(null);

        Assert.Equal(401, http.Response.StatusCode);
        Assert.False(http.Response.Headers.ContainsKey(AuthFailure.HeaderName));
    }

    private sealed class FixedOptions : IOptionsMonitor<ApiKeyAuthenticationOptions>
    {
        public ApiKeyAuthenticationOptions CurrentValue { get; } = new();
        public ApiKeyAuthenticationOptions Get(string? name) => CurrentValue;
        public IDisposable? OnChange(Action<ApiKeyAuthenticationOptions, string?> listener) => null;
    }

    private sealed class NobodyIdentity : ICallerIdentity
    {
        public CallerKind Resolve(HttpContext http) => CallerKind.Anonymous;
    }
}
