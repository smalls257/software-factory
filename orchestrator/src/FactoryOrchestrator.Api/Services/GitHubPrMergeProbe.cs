using System.Net.Http.Headers;
using System.Text.Json;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Api.Services;

/// <summary>Reads GitHub's own merged flag for a pull request, with whichever token is configured (App installation or PAT).</summary>
public sealed class GitHubPrMergeProbe(IGitHubAppTokenProvider tokenProvider) : IPrMergeProbe
{
    private static readonly HttpClient Http = new() { BaseAddress = new Uri("https://api.github.com") };

    public async Task<bool> IsMergedAsync(string repo, int prNumber, CancellationToken ct = default)
    {
        var token = await tokenProvider.GetInstallationTokenAsync(ct);
        using var request = new HttpRequestMessage(HttpMethod.Get, $"/repos/{repo}/pulls/{prNumber}");
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        request.Headers.UserAgent.Add(new ProductInfoHeaderValue("FactoryOrchestrator", "1.0"));
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));
        using var response = await Http.SendAsync(request, ct);
        response.EnsureSuccessStatusCode();
        using var doc = await JsonDocument.ParseAsync(await response.Content.ReadAsStreamAsync(ct), cancellationToken: ct);
        return doc.RootElement.GetProperty("merged").GetBoolean();
    }
}
