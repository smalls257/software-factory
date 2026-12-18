using FactoryOrchestrator.Infrastructure;

namespace FactoryOrchestrator.Tests.Unit.HelperEnv;

public class ToolSessionTokenTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 17, 12, 0, 0, TimeSpan.Zero);

    [Fact]
    public void FreshToken_IsValid() =>
        Assert.True(ToolSessionToken.IsValid("k", ToolSessionToken.Issue("k", Now), Now.AddMinutes(5)));

    [Fact]
    public void ExpiredToken_IsRefused() =>
        Assert.False(ToolSessionToken.IsValid("k", ToolSessionToken.Issue("k", Now), Now.AddDays(2)));

    [Fact]
    public void TokenSignedWithAnotherKey_IsRefused() =>
        Assert.False(ToolSessionToken.IsValid("k", ToolSessionToken.Issue("other", Now), Now));

    [Theory]
    [InlineData("")]
    [InlineData("garbage")]
    [InlineData("99999999999.deadbeef")]
    public void MalformedToken_IsRefused(string token) =>
        Assert.False(ToolSessionToken.IsValid("k", token, Now));

    [Fact]
    public void TamperedExpiry_IsRefused()
    {
        var token = ToolSessionToken.Issue("k", Now);
        var signature = token[(token.IndexOf('.') + 1)..];
        Assert.False(ToolSessionToken.IsValid("k", $"{Now.AddDays(30).ToUnixTimeSeconds()}.{signature}", Now));
    }

    [Fact]
    public void Check_SeparatesAnExpiredWellSignedTokenFromAForgedOne()
    {
        var token = ToolSessionToken.Issue("k", Now);
        Assert.Equal(ToolTokenState.Valid, ToolSessionToken.Check("k", token, Now));
        Assert.Equal(ToolTokenState.Expired, ToolSessionToken.Check("k", token, Now.AddDays(2)));
        Assert.Equal(ToolTokenState.Invalid, ToolSessionToken.Check("other", token, Now.AddDays(2)));
    }
}
