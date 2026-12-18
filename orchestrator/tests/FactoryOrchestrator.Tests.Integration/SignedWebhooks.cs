using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace FactoryOrchestrator.Tests.Integration;

/// <summary>
/// Known webhook secrets for the integration host, plus builders for deliveries that
/// carry valid credentials. The controllers refuse unsigned deliveries (fail closed), so
/// every test that posts a webhook must go through these builders.
/// </summary>
public static class SignedWebhooks
{
    public const string GitHubSecret = "test-github-webhook-secret";
    public const string JiraSecret = "test-jira-webhook-secret";
    public const string AlertSecret = "test-alert-webhook-secret";

    /// <summary>
    /// The controllers prefer the process environment over IConfiguration, so a developer's
    /// shell secret would win over UseSetting. Pinning the env vars makes the host deterministic.
    /// </summary>
    public static void PinSecretsInProcess()
    {
        Environment.SetEnvironmentVariable("GITHUB_WEBHOOK_SECRET", GitHubSecret);
        Environment.SetEnvironmentVariable("JIRA_WEBHOOK_SECRET", JiraSecret);
        Environment.SetEnvironmentVariable("FACTORY_WEBHOOK_SECRET", AlertSecret);
    }

    public static string Sign(string body, string secret) =>
        "sha256=" + Convert.ToHexString(HMACSHA256.HashData(Encoding.UTF8.GetBytes(secret), Encoding.UTF8.GetBytes(body))).ToLowerInvariant();

    public static HttpRequestMessage GitHubDelivery(string eventType, object payload)
    {
        var request = UnsignedGitHubDelivery(eventType, payload);
        var body = request.Content!.ReadAsStringAsync().GetAwaiter().GetResult();
        request.Headers.Add("X-Hub-Signature-256", Sign(body, GitHubSecret));
        return request;
    }

    public static HttpRequestMessage UnsignedGitHubDelivery(string eventType, object payload)
    {
        var request = new HttpRequestMessage(HttpMethod.Post, "/webhooks/github") { Content = JsonBody(payload) };
        request.Headers.Add("X-GitHub-Event", eventType);
        return request;
    }

    public static HttpRequestMessage JiraDelivery(object payload)
    {
        var request = new HttpRequestMessage(HttpMethod.Post, "/webhooks/jira") { Content = JsonBody(payload) };
        var body = request.Content.ReadAsStringAsync().GetAwaiter().GetResult();
        request.Headers.Add("X-Hub-Signature-256", Sign(body, JiraSecret));
        return request;
    }

    public static HttpRequestMessage WithAlertToken(HttpRequestMessage request)
    {
        request.Headers.Add("X-Factory-Webhook-Token", AlertSecret);
        return request;
    }

    private static StringContent JsonBody(object payload) =>
        new(JsonSerializer.Serialize(payload), Encoding.UTF8, "application/json");
}
