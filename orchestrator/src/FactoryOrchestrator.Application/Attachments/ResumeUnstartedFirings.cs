using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Attachments;

/// <summary>
/// Re-drives firings the decider admitted whose run was never recorded: the process died
/// between committing the admission and submitting the run. Submission is idempotent per
/// firing, so a sweep that races a live submission starts nothing twice.
/// </summary>
public sealed class ResumeUnstartedFiringsHandler(
    ITriggerRuntime runtime, IFiringStarts starts, ILogger<ResumeUnstartedFiringsHandler> log)
{
    public static readonly TimeSpan GracePeriod = TimeSpan.FromMinutes(2);

    public async Task<int> HandleAsync(CancellationToken ct)
    {
        var unstarted = await runtime.ListUnstartedAsync(GracePeriod, ct);
        if (unstarted.Count == 0)
            return 0;
        log.LogWarning("Resuming {Count} trigger firing(s) admitted but never started", unstarted.Count);
        await starts.StartAsync(unstarted, ct);
        return unstarted.Count;
    }
}
