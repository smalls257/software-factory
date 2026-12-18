using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Serialization;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Infrastructure.Composition;

/// <summary>Identifies which Loop version to cut a Pin from.</summary>
public sealed record LoopRef(string Name, int Version);

public interface IPinClient
{
    /// Asks context-service to resolve `loopRef` (with `parameters` bound) into an
    /// immutable, hashed closure -- one call, one transaction (spec §"3 · Cut the Pin").
    Task<Pin> CutPinAsync(
        LoopRef loopRef,
        string @namespace,
        IReadOnlyDictionary<string, object?> parameters,
        CancellationToken ct = default);

    /// Fetches an already-cut, immutable Pin by id. Distinct from CutPinAsync: this
    /// never mints a new Pin, it re-reads one that already exists -- the operation
    /// the worker needs to obtain its closure exactly once, before cycle 0, so every
    /// cycle of a run executes the same definitions even if the Loop is republished mid-run.
    Task<Pin> GetPinAsync(Guid pinId, CancellationToken ct = default);
}

/// <summary>
/// POSTs to context-service's `/pins`. Follows HttpCatalogResolver's shape: a typed
/// HttpClient whose BaseAddress and auth are configured by DI (ContextServiceApiKeyHandler),
/// not by this class. `/pins` sits behind the default-deny X-Api-Key middleware and is not
/// on the public allowlist -- omitting the key here would not fail loud, it would fail with
/// a 401 that looks like a routing bug instead of a missing credential.
/// </summary>
public sealed class HttpPinClient(
    HttpClient httpClient,
    ILogger<HttpPinClient>? logger = null) : IPinClient
{
    private static readonly JsonSerializerOptions JsonOpts = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
    };

    public async Task<Pin> CutPinAsync(
        LoopRef loopRef,
        string @namespace,
        IReadOnlyDictionary<string, object?> parameters,
        CancellationToken ct = default)
    {
        logger?.LogDebug(
            "Cutting pin for loop {LoopName}@{LoopVersion} in namespace {Namespace}",
            loopRef.Name, loopRef.Version, @namespace);

        var response = await PostPinRequestAsync(loopRef, @namespace, parameters, ct);
        await ThrowIfRefusedAsync(response, ct);

        var pin = await response.Content.ReadFromJsonAsync<Pin>(JsonOpts, ct);
        return pin ?? throw new InvalidOperationException(
            "context-service returned a 2xx from /pins with an empty body");
    }

    // A connection failure or timeout says nothing about the loop, so it must not read as a refusal.
    private async Task<HttpResponseMessage> PostPinRequestAsync(
        LoopRef loopRef, string @namespace, IReadOnlyDictionary<string, object?> parameters, CancellationToken ct)
    {
        try
        {
            return await httpClient.PostAsJsonAsync("/pins", BuildRequestBody(loopRef, @namespace, parameters), JsonOpts, ct);
        }
        catch (Exception ex) when (ex is HttpRequestException || (ex is TaskCanceledException && !ct.IsCancellationRequested))
        {
            throw new PinStoreUnavailableException($"context-service /pins unreachable: {ex.Message}", ex);
        }
    }

    // 4xx: the store understood and refused, so the same request will be refused again.
    // 5xx and anything else non-2xx: the store failed, so the same request may succeed later.
    private static async Task ThrowIfRefusedAsync(HttpResponseMessage response, CancellationToken ct)
    {
        if (response.IsSuccessStatusCode) return;
        var detail = await ReadRefusalDetailAsync(response, ct);
        var status = (int)response.StatusCode;
        if (status == 404)
            throw new PinLoopNotFoundException(detail);
        if (status is >= 400 and < 500)
            throw new PinUnresolvedException(detail);
        throw new PinStoreUnavailableException($"context-service /pins answered {status}: {detail}");
    }

    // context-service answers {"detail": "..."}; any other body is passed on whole, capped.
    private static async Task<string> ReadRefusalDetailAsync(HttpResponseMessage response, CancellationToken ct)
    {
        var body = await response.Content.ReadAsStringAsync(ct);
        try
        {
            using var doc = JsonDocument.Parse(body);
            if (doc.RootElement.ValueKind == JsonValueKind.Object && doc.RootElement.TryGetProperty("detail", out var detail))
                body = detail.ValueKind == JsonValueKind.String ? detail.GetString()! : detail.GetRawText();
        }
        catch (JsonException) { /* not JSON: the raw body is the detail */ }
        return body.Length > 500 ? body[..500] : body;
    }

    public async Task<Pin> GetPinAsync(Guid pinId, CancellationToken ct = default)
    {
        logger?.LogDebug("Fetching pin {PinId}", pinId);

        var response = await httpClient.GetAsync($"/pins/{pinId}", ct);

        if (response.StatusCode == System.Net.HttpStatusCode.NotFound)
            throw new KeyNotFoundException($"Pin '{pinId}' not found");

        response.EnsureSuccessStatusCode();

        var pin = await response.Content.ReadFromJsonAsync<Pin>(JsonOpts, ct);
        return pin ?? throw new InvalidOperationException(
            $"context-service returned a 2xx from /pins/{pinId} with an empty body");
    }

    // "loop" is the composite "name@version" string, not {name, version} -- the design's
    // reference grammar is `[namespace/]name@version`, parsed identically everywhere. An
    // object form would quietly introduce a second grammar for the same concept. A4's
    // /pins router also enforces this: a bare name is rejected with 422 rather than
    // resolved, so a pin's own loop version can never float to "latest".
    private static object BuildRequestBody(
        LoopRef loopRef, string @namespace, IReadOnlyDictionary<string, object?> parameters) => new
    {
        loop = $"{loopRef.Name}@{loopRef.Version}",
        @namespace,
        @params = parameters,
    };
}
