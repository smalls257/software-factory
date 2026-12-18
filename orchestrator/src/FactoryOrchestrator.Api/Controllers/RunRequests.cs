using System.Text.Json;
using System.Text.RegularExpressions;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Api.Controllers;

public record GateDecisionRequest(string? Comment);
public record SavePrUrlRequest(string PrUrl);
public record CreateStepRequest(string NodeName, string Status, string? CommitSha, JsonElement? Metadata, int? CycleNumber);
public record UpdateStepRequest(string Status, string? CommitSha, JsonElement? Metadata, string? Output);
public record RewindRequest(Guid StepId, string StartNode);

public class PostOutputRequest
{
    public IEnumerable<RunOutputChunk> Chunks { get; set; } = new List<RunOutputChunk>();
}

internal static class RunPrWebhookMapper
{
    public static (string? Repo, int? PrNumber) ParsePrUrl(string? prUrl)
    {
        if (string.IsNullOrEmpty(prUrl)) return (null, null);
        var match = Regex.Match(prUrl, @"github\.com/([^/]+/[^/]+)/pull/(\d+)");
        return match.Success
            ? (match.Groups[1].Value, int.Parse(match.Groups[2].Value))
            : (null, null);
    }

    public static object ToWebhookDto(WebhookEvent e) => new
    {
        id = e.Id,
        deliveryId = e.DeliveryId,
        eventType = e.EventType,
        action = e.Action,
        repo = e.Repo,
        prNumber = e.PrNumber,
        receivedAt = e.ReceivedAt,
        handled = e.Handled,
        handlerResult = e.HandlerResult,
        payload = JsonSerializer.Deserialize<JsonElement>(e.Payload.RootElement.GetRawText()),
    };
}
