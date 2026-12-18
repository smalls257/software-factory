using FactoryOrchestrator.Core.Attachments;

namespace FactoryOrchestrator.Tests.Unit.Attachments;

public class AuthorTrustTests
{
    [Theory]
    [InlineData("OWNER")]
    [InlineData("member")]
    [InlineData("COLLABORATOR")]
    public void RepoInsiders_MayStartARunByDefault(string association) =>
        Assert.Null(AuthorTrust.UntrustedReason("dev", association, null));

    [Theory]
    [InlineData("NONE")]
    [InlineData("CONTRIBUTOR")]
    [InlineData("FIRST_TIME_CONTRIBUTOR")]
    [InlineData("")]
    public void Strangers_AreRefusedByDefault_WithAReasonNamingThem(string association)
    {
        var reason = AuthorTrust.UntrustedReason("mallory", association, null);
        Assert.NotNull(reason);
        Assert.Contains("mallory", reason);
    }

    [Fact]
    public void ExplicitList_ReplacesTheAssociationDefault()
    {
        Assert.Null(AuthorTrust.UntrustedReason("Trusted-Contrib", "CONTRIBUTOR", ["trusted-contrib"]));
        Assert.NotNull(AuthorTrust.UntrustedReason("dev", "OWNER", ["someone-else"]));
    }

    [Fact]
    public void EmptyList_IsTheDefault_NotAnOpenDoor() =>
        Assert.NotNull(AuthorTrust.UntrustedReason("mallory", "NONE", []));
}
