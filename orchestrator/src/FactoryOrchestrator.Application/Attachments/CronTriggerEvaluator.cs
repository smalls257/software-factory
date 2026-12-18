using FactoryOrchestrator.Core;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Attachments;

public interface ICronTriggerEvaluator
{
    Task<int> EvaluateDueAsync(DateTime utcNow, CancellationToken ct = default);
}

/// <summary>
/// Evaluates active cron triggers against UTC minute buckets using deterministic idempotency keys.
/// Prevents missed or duplicate firings across the 30-second scheduler polling ticks.
/// </summary>
public sealed class CronTriggerEvaluator(
    ITriggerRepository triggers,
    ITriggerFiringRepository firings,
    IFiringEngine engine,
    ILogger<CronTriggerEvaluator> logger) : ICronTriggerEvaluator
{
    public async Task<int> EvaluateDueAsync(DateTime utcNow, CancellationToken ct = default)
    {
        var utc = utcNow.Kind == DateTimeKind.Utc ? utcNow : DateTime.SpecifyKind(utcNow, DateTimeKind.Utc);
        var cronTriggers = await triggers.ListByEventKindAsync("cron", ct);
        var started = 0;
        foreach (var trigger in cronTriggers)
        {
            if (trigger.State != TriggerState.Active || trigger.Firing is not FiringSpec.Cron cron)
                continue;
            if (!CronScheduleMatcher.Matches(cron.Schedule, utc, cron.Timezone))
                continue;
            if (await TryFireTriggerAsync(trigger, cron, utc, ct))
                started++;
        }
        return started;
    }

    private async Task<bool> TryFireTriggerAsync(Trigger trigger, FiringSpec.Cron cron, DateTime utc, CancellationToken ct)
    {
        var dedupeKey = $"cron:{trigger.Id:D}:{utc:yyyyMMddHHmm}";
        try
        {
            return await FireSingleAsync(trigger, cron, utc, dedupeKey, ct);
        }
        catch (Exception ex) when (!ex.IsCancellationOf(ct))
        {
            logger.LogError(ex, "Cron evaluation failed for trigger {TriggerId} ({DedupeKey})", trigger.Id, dedupeKey);
            return false;
        }
    }

    private async Task<bool> FireSingleAsync(Trigger trigger, FiringSpec.Cron cron, DateTime utc, string dedupeKey, CancellationToken ct)
    {
        var evt = new CronTickEvent(trigger.Id.ToString("D"), cron.Schedule, utc.ToString("O"));
        var payload = evt.Fields();
        var missing = trigger.UnboundEventFields(payload);
        var firing = new NewFiring(
            Guid.NewGuid(), trigger.Id, "cron", dedupeKey, payload,
            missing.Count == 0 ? FiringOutcome.Pending : FiringOutcome.RejectedPayload,
            missing.Count == 0 ? null : $"event missing field(s): {string.Join(", ", missing)}");
        if (await firings.TryInsertAsync(firing, ct) == FiringInsert.Duplicate)
            return false;
        if (missing.Count > 0)
            return false;
        return await engine.DeliverAsync(trigger.Id, new FiringInput.Fire(firing.Id));
    }
}
