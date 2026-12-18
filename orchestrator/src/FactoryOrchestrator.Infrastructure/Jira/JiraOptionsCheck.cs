using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Infrastructure.Jira;

public static class JiraOptionsCheck
{
    /// <summary>
    /// The settings an enabled Jira integration cannot work without. The client is built lazily,
    /// so without this check an empty base URL surfaced as a 500 on every task claim instead of at boot.
    /// </summary>
    public static IReadOnlyList<string> MissingRequiredSettings(JiraOptions options)
    {
        var missing = new List<string>();
        if (!Uri.TryCreate(options.BaseUrl, UriKind.Absolute, out _)) missing.Add("Jira:BaseUrl");
        if (string.IsNullOrWhiteSpace(options.Email)) missing.Add("Jira:Email");
        return missing;
    }
}
