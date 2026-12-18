using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Api.Services;

/// <summary>Authenticated transport to the GitHub REST API: token, auth mode, and request/response handling.</summary>
public interface IGitHubApiClient
{
    string GetAuthMode();
    Task<string> GetTokenAsync(CancellationToken ct);
    /// <summary>Sends with a token the caller already fetched, so a multi-call flow mints one token.</summary>
    Task<T> SendAsync<T>(HttpMethod method, string url, string token, object? body = null, CancellationToken ct = default);
    Task<T> SendApiAsync<T>(HttpMethod method, string url, object? body = null, CancellationToken ct = default);
    Task SendNoContentApiAsync(HttpMethod method, string url, object? body = null, CancellationToken ct = default);
}

public sealed class GitHubApiClient(IGitHubAppTokenProvider tokenProvider, HttpClient http, Func<string>? getAuthMode = null) : IGitHubApiClient
{
    public static readonly HttpClient DefaultHttp = new() { BaseAddress = new Uri("https://api.github.com") };

    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    public string GetAuthMode() => getAuthMode?.Invoke() ?? tokenProvider.GetAuthMode();

    public Task<string> GetTokenAsync(CancellationToken ct) => tokenProvider.GetInstallationTokenAsync(ct);

    public async Task<T> SendApiAsync<T>(
        HttpMethod method, string url, object? body = null, CancellationToken ct = default)
    {
        var token = await GetTokenAsync(ct);
        return await SendAsync<T>(method, url, token, body, ct);
    }


    public async Task SendNoContentApiAsync(
        HttpMethod method, string url, object? body = null, CancellationToken ct = default)
    {
        var token = await GetTokenAsync(ct);
        var req = BuildRequest(method, url, token, body);
        var response = await http.SendAsync(req, ct);
        if (!response.IsSuccessStatusCode)
            throw GitHubApiException.From(method, url, response, await response.Content.ReadAsStringAsync(ct));
    }

    private HttpRequestMessage BuildRequest(HttpMethod method, string url, string token, object? body = null)
    {
        var req = new HttpRequestMessage(method, url);
        req.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        req.Headers.UserAgent.Add(new ProductInfoHeaderValue("FactoryOrchestrator", "1.0"));
        req.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));
        req.Headers.Add("X-GitHub-Api-Version", "2022-11-28");
        if (body is not null)
            req.Content = new StringContent(JsonSerializer.Serialize(body, JsonOpts), Encoding.UTF8, "application/json");
        return req;
    }

    public async Task<T> SendAsync<T>(HttpMethod method, string url, string token, object? body = null, CancellationToken ct = default)
    {
        var req = BuildRequest(method, url, token, body);
        var response = await http.SendAsync(req, ct);
        var json = await response.Content.ReadAsStringAsync(ct);
        if (!response.IsSuccessStatusCode)
            throw GitHubApiException.From(method, url, response, json);
        return JsonSerializer.Deserialize<T>(json, JsonOpts)!;
    }
}
