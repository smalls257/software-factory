using System.Net;
using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;

namespace FactoryOrchestrator.Infrastructure.Composition;

public sealed class HttpLoopRegistryClient(HttpClient http) : ILoopRegistryClient
{
    public async Task<Maybe<LoopVersionInfo>> GetVersionAsync(string name, int? version, CancellationToken ct)
    {
        var url = $"/loops/{Uri.EscapeDataString(name)}?namespace=local" + (version is int v ? $"&version={v}" : "");
        using var response = await http.GetAsync(url, ct);
        if (response.StatusCode == HttpStatusCode.NotFound)
            return Maybe<LoopVersionInfo>.None;
        response.EnsureSuccessStatusCode();
        using var doc = JsonDocument.Parse(await response.Content.ReadAsStringAsync(ct));
        var root = doc.RootElement;
        var info = new ExactLoopRef(root.GetProperty("name").GetString()!, root.GetProperty("version").GetInt32());
        return new LoopVersionInfo(info.Name, info.Version, ParamsOf(root, info));
    }

    // Matches context-service pin_resolver: a slot is required when its default is absent or null.
    private static IReadOnlyList<DeclaredParam> ParamsOf(JsonElement root, ExactLoopRef loopRef)
    {
        if (!root.TryGetProperty("params", out var declared) || declared.ValueKind == JsonValueKind.Null)
            return [];
        if (declared.ValueKind == JsonValueKind.Object && !declared.EnumerateObject().MoveNext())
            return [];
        if (declared.ValueKind != JsonValueKind.Array)
            throw new UnsupportedLoopVersionException(loopRef.ToString(), $"params is {declared.ValueKind}, not a list of declared slots");
        return declared.EnumerateArray().Select(p => new DeclaredParam(
            p.GetProperty("name").GetString()!,
            !p.TryGetProperty("default", out var d) || d.ValueKind == JsonValueKind.Null)).ToList();
    }
}
