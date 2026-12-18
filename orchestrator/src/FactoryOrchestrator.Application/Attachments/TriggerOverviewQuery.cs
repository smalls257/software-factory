using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Attachments;

public sealed record TriggerOverview(Trigger Trigger, TriggerFiring? LastFiring, DateTime? LastEventReceived, bool? UpdateAvailable, int? LatestVersion);

public sealed class TriggerOverviewQuery(
    ITriggerRepository triggers, ITriggerFiringRepository firings, IWebhookReceiptRepository receipts,
    ILoopRegistryClient registry, ILogger<TriggerOverviewQuery> log)
{
    public async Task<IReadOnlyList<TriggerOverview>> ListAsync(Guid projectId, CancellationToken ct) =>
        await DescribeAllAsync(await triggers.ListForProjectAsync(projectId, ct), ct);

    public async Task<Maybe<TriggerOverview>> GetAsync(Guid triggerId, CancellationToken ct)
    {
        var trigger = await triggers.GetAsync(triggerId, ct);
        return trigger.HasNoValue ? Maybe<TriggerOverview>.None : (await DescribeAllAsync([trigger.Value], ct))[0];
    }

    // Registry lookups run once per distinct loop and concurrently, so a hung registry costs
    // one timeout for the whole list rather than one per Trigger. The database reads stay
    // sequential: they are short local queries, and fanning them out would take one pooled
    // connection per Trigger for a single page load.
    private async Task<IReadOnlyList<TriggerOverview>> DescribeAllAsync(IReadOnlyList<Trigger> all, CancellationToken ct)
    {
        var latestByLoop = await LatestVersionsAsync(all, ct);
        var overviews = new List<TriggerOverview>();
        foreach (var trigger in all)
            overviews.Add(await DescribeAsync(trigger, latestByLoop, ct));
        return overviews;
    }

    private async Task<TriggerOverview> DescribeAsync(Trigger trigger, IReadOnlyDictionary<string, int?> latestByLoop, CancellationToken ct)
    {
        var lastFiring = (await firings.ListForTriggerAsync(trigger.Id, 1, ct)).FirstOrDefault();
        var lastEvent = trigger.Firing.EventKind is string kind ? await LastEventAsync(trigger, kind, ct) : null;
        if (!LoopBinding.TryParse(trigger.LoopRef, out var binding))
            return new TriggerOverview(trigger, lastFiring, lastEvent, null, null);
        var latest = latestByLoop[binding.Name];
        return new TriggerOverview(trigger, lastFiring, lastEvent, UpdateAvailable(binding, latest), latest);
    }

    // A binding that follows the newest version has nothing to upgrade to, even while the
    // registry is unreachable; a pinned one is unknown (null) until the newest is known.
    private static bool? UpdateAvailable(LoopBinding binding, int? latest) =>
        binding.PinnedVersion is not int pinned ? false : latest is null ? null : latest > pinned;

    private async Task<IReadOnlyDictionary<string, int?>> LatestVersionsAsync(IReadOnlyList<Trigger> all, CancellationToken ct)
    {
        var loopNames = all.Select(t => LoopBinding.TryParse(t.LoopRef, out var parsed) ? parsed.Name : null)
            .OfType<string>().Distinct().ToList();
        var latest = await Task.WhenAll(loopNames.Select(name => LatestVersionAsync(name, ct)));
        return loopNames.Zip(latest).ToDictionary(pair => pair.First, pair => pair.Second);
    }

    // Jira events are keyed by Jira project, merges by repo — the same keys intake writes.
    private Task<DateTime?> LastEventAsync(Trigger trigger, string kind, CancellationToken ct) =>
        receipts.LastReceivedAsync(trigger.Firing is FiringSpec.JiraTransition jira ? jira.ProjectKey : trigger.Repo, kind, ct);

    // "Update available" is a sensor, not a gate: an unreachable registry must not hide the
    // Trigger list. It reports unknown (null) — never false — and logs why.
    private async Task<int?> LatestVersionAsync(string loopName, CancellationToken ct)
    {
        try
        {
            var latest = await registry.GetVersionAsync(loopName, null, ct);
            return latest.HasValue ? latest.Value.Version : null;
        }
        catch (Exception ex) when (IsRegistryDegradation(ex, ct))
        {
            log.LogWarning(ex, "Latest version of {Loop} unknown: loop registry unreachable or unreadable", loopName);
            return null;
        }
    }

    // A timeout surfaces as TaskCanceledException with the caller's token still live; a caller
    // who really cancelled must keep propagating.
    private static bool IsRegistryDegradation(Exception ex, CancellationToken ct) => ex switch
    {
        HttpRequestException or System.Text.Json.JsonException or InvalidOperationException => true,
        TaskCanceledException => !ct.IsCancellationRequested,
        _ => false,
    };
}
