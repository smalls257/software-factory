using System.Text;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Jira;
using Microsoft.Extensions.Options;

namespace FactoryOrchestrator.Tests.Unit.Jira;

public sealed class TokenAuthProviderTests
{
    [Fact]
    public async Task GetTokenAsync_returns_base64_email_colon_token()
    {
        var opts = Options.Create(new JiraOptions { Email = "dev@co.com" });
        var sut = new TokenAuthProvider(opts, "test-token");

        var result = await sut.GetTokenAsync();

        var expected = Convert.ToBase64String(Encoding.UTF8.GetBytes("dev@co.com:test-token"));
        Assert.Equal(expected, result);
    }
}
