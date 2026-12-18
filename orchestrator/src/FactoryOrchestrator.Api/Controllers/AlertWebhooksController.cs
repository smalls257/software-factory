using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using FactoryOrchestrator.Api.Services;
using FactoryOrchestrator.Application.Attachments;
using FactoryOrchestrator.Core.Attachments;
using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

/// Inbound alert webhook endpoint normalizing Grafana, Datadog, PagerDuty, AWS CloudWatch/SNS, and generic payloads.
[ApiController]
[AllowAnonymous]
[Route("api/webhooks/alerts")]
public sealed class AlertWebhooksController(
    TriggerEventIntake triggerIntake, IConfiguration configuration, ILogger<AlertWebhooksController> logger) : ControllerBase
{
    [HttpPost]
    public async Task<IActionResult> ReceiveAlert(CancellationToken ct)
    {
        if (WebhookAuthAndAudit.RefuseUnlessValid(CheckToken(), logger, "Alert") is { } refusal) return refusal;
        using var reader = new StreamReader(Request.Body, Encoding.UTF8);
        var rawBody = await reader.ReadToEndAsync(ct);
        JsonDocument doc;
        try { doc = JsonDocument.Parse(rawBody); }
        catch (JsonException) { return BadRequest(new { error = "Invalid JSON payload" }); }
        using (doc)
        {
            if (Str(doc.RootElement, "Type") == "SubscriptionConfirmation")
                return Ok(new { status = "sns_subscription_confirmation" });
            var (evt, dedupeKey) = ParseAlert(doc.RootElement);
            var report = await triggerIntake.AcceptAsync(evt, dedupeKey, ct);
            logger.LogInformation("Alert webhook {Source} ({AlertName}) -> {Matched} matched, {Started} started", evt.Source, evt.AlertName, report.Matched, report.Started);
            return Ok(report);
        }
    }

    private WebhookAuth CheckToken()
    {
        var secret = Environment.GetEnvironmentVariable("FACTORY_WEBHOOK_SECRET") ?? configuration["Factory:WebhookSecret"];
        return WebhookAuthAndAudit.CheckToken(secret, Request.Headers["X-Factory-Webhook-Token"].FirstOrDefault());
    }

    internal static (AlertWebhookEvent Event, string DedupeKey) ParseAlert(JsonElement root)
    {
        if (HasAny(root, "AlarmName") || Str(root, "Type") == "Notification") return ParseCloudWatch(root);
        if (HasAny(root, "alerts", "commonLabels", "ruleName")) return ParseGrafana(root);
        if (Obj(root, "event") is not null || HasAny(root, "messages")) return ParsePagerDuty(root);
        if (HasAny(root, "alert_id", "alert_type", "alert_status")) return ParseDatadog(root);
        return ParseGeneric(root);
    }

    private static (AlertWebhookEvent, string) ParseCloudWatch(JsonElement root)
    {
        var alarm = TryParseInnerJson(Str(root, "Message"), out var innerDoc) ? innerDoc!.RootElement : root;
        using (innerDoc)
        {
            var name = Coalesce("cloudwatch-alarm", Str(alarm, "AlarmName"), Str(root, "Subject"));
            var status = Coalesce("ALARM", Str(alarm, "NewStateValue"));
            var id = Coalesce($"{name}:{Coalesce(status, Str(alarm, "StateChangeTime"))}", Str(root, "MessageId"));
            return (new AlertWebhookEvent("cloudwatch", name, Coalesce(status == "ALARM" ? "critical" : "info", Str(alarm, "Severity")),
                status, Coalesce("", Str(alarm, "Namespace"), Str(Obj(alarm, "Trigger"), "Namespace")),
                Coalesce("", Str(alarm, "NewStateReason"), Str(root, "Message")), Coalesce("", Str(alarm, "AlarmArn"), Str(root, "TopicArn"))), $"alert:cloudwatch:{id}");
        }
    }

    private static (AlertWebhookEvent, string) ParseGrafana(JsonElement root)
    {
        var (labels, ann, first) = (Obj(root, "commonLabels"), Obj(root, "commonAnnotations"), First(root, "alerts"));
        var name = Coalesce("grafana-alert", Str(labels, "alertname"), Str(root, "title"), Str(root, "ruleName"));
        var status = Coalesce("firing", Str(root, "status"), Str(root, "state"));
        var id = Coalesce(name, Str(root, "groupKey"), Str(first, "fingerprint"), Str(root, "ruleId"));
        return (new AlertWebhookEvent("grafana", name, Coalesce(status is "firing" or "alerting" ? "critical" : "info", Str(labels, "severity")),
            status, Coalesce("", Str(labels, "service"), Str(labels, "job")), Coalesce("", Str(ann, "summary"), Str(ann, "description"), Str(root, "message")), Coalesce("", Str(first, "generatorURL"), Str(root, "externalURL"), Str(root, "ruleUrl"))), $"alert:grafana:{id}:{status}");
    }

    private static (AlertWebhookEvent, string) ParsePagerDuty(JsonElement root)
    {
        var ev = Obj(root, "event");
        var msg = ev is null ? First(root, "messages") : null;
        var inc = ev is not null ? Obj(ev, "data") : Obj(msg, "incident");
        var svc = Obj(inc, "service");
        var name = Coalesce("pagerduty-incident", Str(inc, "title"), Str(ev, "event_type"), Str(msg, "event"));
        var status = Coalesce("triggered", Str(inc, "status"), Str(ev, "event_type"), Str(msg, "event"));
        var id = Coalesce(name, Str(ev, "id"), Str(msg, "id"), Str(inc, "id"));
        return (new AlertWebhookEvent("pagerduty", name, Coalesce("high", Str(inc, "urgency")), status, Coalesce("", Str(svc, "summary"), Str(svc, "name")), Coalesce(name, Str(inc, "description")), Coalesce("", Str(inc, "html_url"))), $"alert:pagerduty:{id}");
    }

    private static (AlertWebhookEvent, string) ParseDatadog(JsonElement root)
    {
        var name = Coalesce("datadog-alert", Str(root, "title"), Str(root, "event_title"));
        var status = Coalesce("triggered", Str(root, "alert_transition"), Str(root, "alert_status"), Str(root, "alert_type"));
        var id = Coalesce(name, Str(root, "id"), Str(root, "alert_id"));
        return (new AlertWebhookEvent("datadog", name, Coalesce("normal", Str(root, "priority"), Str(root, "alert_type")), status, Coalesce("", Str(root, "service"), Str(root, "hostname")), Coalesce("", Str(root, "body")), Coalesce("", Str(root, "link"))), $"alert:datadog:{id}:{Coalesce(status, Str(root, "last_updated"))}");
    }

    private static (AlertWebhookEvent, string) ParseGeneric(JsonElement root)
    {
        var src = Coalesce("generic", Str(root, "source"));
        var name = Coalesce("alert", Str(root, "alert_name"), Str(root, "title"), Str(root, "name"));
        var status = Coalesce("firing", Str(root, "status"));
        var id = Coalesce($"{name}:{status}:{Coalesce("", Str(root, "timestamp"))}", Str(root, "id"));
        return (new AlertWebhookEvent(src, name, Coalesce("warning", Str(root, "severity")), status, Coalesce("", Str(root, "service")), Coalesce("", Str(root, "summary"), Str(root, "message"), Str(root, "description")), Coalesce("", Str(root, "alert_url"), Str(root, "url"))), Coalesce($"alert:{src}:{id}", Str(root, "dedupe_key")));
    }

    private static bool TryParseInnerJson(string? raw, out JsonDocument? doc)
    {
        doc = null;
        if (string.IsNullOrWhiteSpace(raw)) return false;
        try { doc = JsonDocument.Parse(raw); return true; } catch (JsonException) { return false; }
    }
    private static bool HasAny(JsonElement root, params string[] keys) => keys.Any(k => root.TryGetProperty(k, out _));
    private static string Coalesce(string fallback, params string?[] values) => values.FirstOrDefault(v => !string.IsNullOrEmpty(v)) ?? fallback;
    private static JsonElement? Obj(JsonElement? el, string k) => el is { ValueKind: JsonValueKind.Object } o && o.TryGetProperty(k, out var v) && v.ValueKind == JsonValueKind.Object ? v : null;
    private static JsonElement? First(JsonElement el, string k) => el.ValueKind == JsonValueKind.Object && el.TryGetProperty(k, out var a) && a.ValueKind == JsonValueKind.Array && a.GetArrayLength() > 0 ? a[0] : null;
    private static string? Str(JsonElement? el, string k) => el is { ValueKind: JsonValueKind.Object } o && o.TryGetProperty(k, out var v) ? Scalar(v) : null;
    private static string? Scalar(JsonElement v) => v.ValueKind switch { JsonValueKind.String => v.GetString(), JsonValueKind.Number => v.GetRawText(), _ => null };
}
