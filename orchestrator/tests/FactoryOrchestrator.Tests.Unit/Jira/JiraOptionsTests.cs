using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Infrastructure.Jira;

namespace FactoryOrchestrator.Tests.Unit.Jira;

public sealed class JiraOptionsTests
{
    [Fact]
    public void MissingRequiredSettings_NamesTheBaseUrlAndEmail_WhenNeitherIsSet()
    {
        Assert.Equal(["Jira:BaseUrl", "Jira:Email"], JiraOptionsCheck.MissingRequiredSettings(new JiraOptions { Enabled = true }));
    }

    [Fact]
    public void MissingRequiredSettings_RejectsABaseUrlThatIsNotAnAbsoluteUri()
    {
        var options = new JiraOptions { BaseUrl = "your-tenant", Email = "dev@example.com" };
        Assert.Equal(["Jira:BaseUrl"], JiraOptionsCheck.MissingRequiredSettings(options));
    }

    [Fact]
    public void MissingRequiredSettings_IsEmpty_WhenBothAreSet()
    {
        var options = new JiraOptions { BaseUrl = "https://tenant.atlassian.net", Email = "dev@example.com" };
        Assert.Empty(JiraOptionsCheck.MissingRequiredSettings(options));
    }
}
