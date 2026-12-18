using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Application.Webhooks;
using FactoryOrchestrator.Core;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Mediator;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Services;

/// <summary>
/// Request-body reading, HMAC authentication, best-effort audit recording, and background
/// dispatch helpers shared by WebhooksController.
/// </summary>
internal enum WebhookAuth { Valid, Invalid, NotConfigured }

internal static class WebhookAuthAndAudit
{
    public static bool VerifySignature(string payload, string secret, string? signature)
    {
        if (string.IsNullOrEmpty(signature)) return false;

        var hash = HMACSHA256.HashData(Encoding.UTF8.GetBytes(secret), Encoding.UTF8.GetBytes(payload));
        var expected = "sha256=" + Convert.ToHexString(hash).ToLower();
        return CryptographicOperations.FixedTimeEquals(
            Encoding.UTF8.GetBytes(signature),
            Encoding.UTF8.GetBytes(expected));
    }

    /// A boolean cannot say "no secret configured", which is how unconfigured endpoints used to be open.
    public static WebhookAuth CheckSignature(string rawBody, string? secret, string? signature) =>
        !WebhookSecretPolicy.IsUsable(secret) ? WebhookAuth.NotConfigured
        : VerifySignature(rawBody, secret, signature) ? WebhookAuth.Valid : WebhookAuth.Invalid;

    public static WebhookAuth CheckToken(string? expected, string? presented) =>
        !WebhookSecretPolicy.IsUsable(expected) ? WebhookAuth.NotConfigured
        : TokensMatch(expected, presented) ? WebhookAuth.Valid : WebhookAuth.Invalid;

    /// Null means the caller may proceed; otherwise the refusal to return.
    public static IActionResult? RefuseUnlessValid(WebhookAuth auth, ILogger logger, string endpoint)
    {
        if (auth == WebhookAuth.Valid) return null;
        if (auth == WebhookAuth.Invalid)
        {
            logger.LogWarning("{Endpoint} webhook credentials rejected", endpoint);
            return new UnauthorizedObjectResult(new { error = "Invalid webhook credentials" });
        }
        logger.LogError("{Endpoint} webhook refused: no secret is configured, so deliveries cannot be authenticated", endpoint);
        return new ObjectResult(new { error = "Webhook secret not configured" }) { StatusCode = StatusCodes.Status503ServiceUnavailable };
    }

    private static bool TokensMatch(string expected, string? presented) =>
        !string.IsNullOrEmpty(presented) &&
        CryptographicOperations.FixedTimeEquals(Encoding.UTF8.GetBytes(presented), Encoding.UTF8.GetBytes(expected));

    public static async Task<string> ReadRawBodyAsync(HttpRequest request, CancellationToken ct)
    {
        request.EnableBuffering();
        using var reader = new StreamReader(request.Body, Encoding.UTF8, leaveOpen: true);
        var rawBody = await reader.ReadToEndAsync(ct);
        request.Body.Position = 0;
        return rawBody;
    }

    public static async Task ContainIntakeFailureAsync(
        TriggerEventIntake intake, ILogger logger, AttachmentEvent evt, string dedupeKey, string subject, CancellationToken ct)
    {
        try
        {
            var report = await intake.AcceptAsync(evt, dedupeKey, ct);
            logger.LogInformation("Trigger intake for {EventKind} {Subject}: {Report}", evt.Kind, subject, report);
        }
        catch (Exception ex) when (!ex.IsCancellationOf(ct))
        {
            logger.LogError(ex, "Trigger intake failed for {EventKind} {Subject} ({DedupeKey})", evt.Kind, subject, dedupeKey);
        }
    }

    public static async Task<IActionResult> AuditedDispatchAsync(
        IWebhookEventRepository webhookEvents, IWebhookReplayLedger replayLedger, ILogger logger, string? replayKey,
        string eventType, JsonDocument payload, Func<Task<IActionResult>> dispatch, CancellationToken ct)
    {
        var replay = await ClaimOrRefuseReplayAsync(replayLedger, logger, replayKey, eventType, ct);
        if (replay is not null) return replay;
        var (action, repo, prNumber) = Controllers.WebhookPayloads.ExtractLogFields(payload.RootElement);
        var logId = await RecordDeliveryAsync(webhookEvents, logger, replayKey, eventType, action, repo, prNumber, payload, ct);
        var result = "error:unknown";
        try
        {
            var response = await dispatch();
            result = response is OkResult or OkObjectResult
                ? Controllers.WebhookPayloads.ClassifyOkResult(eventType, action)
                : $"error:http-{(response as ObjectResult)?.StatusCode ?? 0}";
            return response;
        }
        catch (Exception ex) { result = $"error:{ex.GetType().Name}"; throw; }
        finally { await CloseDeliveryAsync(webhookEvents, replayLedger, logger, logId, replayKey, result, ct); }
    }

    private static async Task<Guid?> RecordDeliveryAsync(
        IWebhookEventRepository webhookEvents, ILogger logger, string? replayKey, string eventType,
        string? action, string? repo, int? prNumber, JsonDocument payload, CancellationToken ct)
    {
        if (string.IsNullOrEmpty(replayKey)) return null;
        try { return await webhookEvents.RecordAsync(replayKey, eventType, action, repo, prNumber, payload, ct); }
        catch (Exception ex) { logger.LogWarning(ex, "Failed to record webhook event — handler still runs"); return null; }
    }

    private static async Task CloseDeliveryAsync(
        IWebhookEventRepository webhookEvents, IWebhookReplayLedger replayLedger, ILogger logger,
        Guid? logId, string? replayKey, string result, CancellationToken ct)
    {
        if (logId is Guid id)
            try { await webhookEvents.UpdateResultAsync(id, handled: result == "ok", result, ct); }
            catch (Exception ex) { logger.LogWarning(ex, "Failed to update webhook result"); }
        if (string.IsNullOrEmpty(replayKey)) return;
        if (result == "ok") await MarkHandledAsync(replayLedger, logger, replayKey);
        else await ReleaseClaimAsync(replayLedger, logger, replayKey);
    }

    /// Without this the claim stays a lease and the delivery becomes runnable again after it expires,
    /// so a failure here is loud: the handler's work already happened.
    private static async Task MarkHandledAsync(IWebhookReplayLedger replayLedger, ILogger logger, string replayKey)
    {
        try { await replayLedger.MarkHandledAsync(replayKey, CancellationToken.None); }
        catch (Exception ex) { logger.LogError(ex, "Could not mark webhook {ReplayKey} handled; a redelivery after the claim lease expires will run it again", replayKey); }
    }

    /// A failed first attempt is not "handled", so its claim is given back and a legitimate redelivery runs.
    /// Cleanup ignores the request's cancellation: an aborted request must still release, or the delivery is lost.
    private static async Task ReleaseClaimAsync(IWebhookReplayLedger replayLedger, ILogger logger, string replayKey)
    {
        try { await replayLedger.ReleaseAsync(replayKey, CancellationToken.None); }
        catch (Exception ex) { logger.LogError(ex, "Could not release the claim on failed webhook {ReplayKey}; its redelivery will be ignored", replayKey); }
    }

    /// The HMAC covers the body only, so X-GitHub-Delivery is attacker-chosen on a replay. Keying the
    /// dedupe on a hash of the signed body means a captured delivery stays "already handled" however it
    /// is re-sent.
    public static string ReplayKey(string rawBody) =>
        "body-sha256:" + Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(rawBody))).ToLowerInvariant();

    /// Null means this caller owns the delivery: run the handler. The claim is a single atomic insert made
    /// before dispatch, so parallel replays of one captured body cannot all pass a check. If the store cannot
    /// answer, the delivery is refused (503) so the sender shows it as failed and it can be redelivered;
    /// running it blind would let a replay ride out any store outage.
    private static async Task<IActionResult?> ClaimOrRefuseReplayAsync(
        IWebhookReplayLedger replayLedger, ILogger logger, string? replayKey, string eventType, CancellationToken ct)
    {
        if (string.IsNullOrEmpty(replayKey)) return null;
        try
        {
            if (await replayLedger.TryClaimAsync(replayKey, ct)) return null;
            return IgnoreReplay(logger, replayKey, eventType);
        }
        catch (Exception ex) when (!ex.IsCancellationOf(ct))
        {
            return RefuseWhileReplayStoreIsDown(logger, ex, replayKey, eventType);
        }
    }

    private static IActionResult IgnoreReplay(ILogger logger, string replayKey, string eventType)
    {
        WebhookReplayMetrics.Dropped.Add(1, new KeyValuePair<string, object?>("event_type", eventType));
        logger.LogWarning("Ignoring replayed {EventType} delivery {ReplayKey}: it was already claimed", eventType, replayKey);
        return new OkResult();
    }

    private static IActionResult RefuseWhileReplayStoreIsDown(ILogger logger, Exception ex, string replayKey, string eventType)
    {
        logger.LogError(ex, "Could not claim {EventType} delivery {ReplayKey}; refusing it", eventType, replayKey);
        return new ObjectResult(new { error = "Replay store unavailable" }) { StatusCode = StatusCodes.Status503ServiceUnavailable };
    }
}
