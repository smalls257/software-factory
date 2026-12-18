using Microsoft.Extensions.Configuration;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// Decides whether a webhook secret is a real secret. The templates ship `set-me`, and a
/// secret that anyone can read in the repository authenticates nothing.
/// </summary>
internal static class WebhookSecretPolicy
{
    private static readonly string[] Placeholders = ["set-me", "changeme", "change-me", "placeholder", "none", "0"];

    private static readonly (string EnvName, string ConfigKey)[] Settings =
    [
        ("GITHUB_WEBHOOK_SECRET", "GitHub:WebhookSecret"),
        ("JIRA_WEBHOOK_SECRET", "Jira:WebhookSecret"),
        ("FACTORY_WEBHOOK_SECRET", "Factory:WebhookSecret"),
    ];

    public static bool IsUsable(string? secret) =>
        !string.IsNullOrWhiteSpace(secret) && !IsPlaceholder(secret);

    /// Blank is "webhooks off" (requests get 503); a placeholder is a misconfiguration that looks configured.
    public static IReadOnlyList<string> PlaceholderSettings(IConfiguration configuration) =>
        Settings
            .Where(setting => IsPlaceholder(configuration[setting.EnvName] ?? configuration[setting.ConfigKey]))
            .Select(setting => $"{setting.EnvName} is a placeholder value; run `factory init` or set a real secret")
            .ToList();

    public static void RefuseStartupWithPlaceholders(IConfiguration configuration)
    {
        var problems = PlaceholderSettings(configuration);
        if (problems.Count > 0) throw new InvalidOperationException(string.Join("; ", problems));
    }

    private static bool IsPlaceholder(string? secret) =>
        !string.IsNullOrEmpty(secret) &&
        (string.IsNullOrWhiteSpace(secret) || Placeholders.Contains(secret.Trim(), StringComparer.OrdinalIgnoreCase));
}
