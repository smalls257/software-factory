using System.Net.Http.Headers;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.GitHub;

/// <summary>GET /user with the token: the cheapest call that fails on an expired or revoked credential.</summary>
public sealed class GitHubTokenValidator(HttpClient http) : IGitHubTokenValidator
{
    public async Task<GitHubTokenCheck> CheckAsync(string token, CancellationToken ct = default)
    {
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Get, "/user");
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
            request.Headers.UserAgent.ParseAdd("software-factory");
            using var response = await http.SendAsync(request, ct);
            return await DescribeAsync(response, ct);
        }
        catch (HttpRequestException ex)
        {
            return GitHubTokenCheck.Unreachable(ex.Message);
        }
        catch (TaskCanceledException ex) when (!ct.IsCancellationRequested)
        {
            return GitHubTokenCheck.Unreachable(ex.Message);
        }
    }

    private static async Task<GitHubTokenCheck> DescribeAsync(HttpResponseMessage response, CancellationToken ct)
    {
        if (!response.IsSuccessStatusCode)
            return GitHubTokenCheck.Rejected((int)response.StatusCode);
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync(ct));
        var login = body.RootElement.TryGetProperty("login", out var value) ? value.GetString() : null;
        return GitHubTokenCheck.Valid(login ?? "");
    }
}
