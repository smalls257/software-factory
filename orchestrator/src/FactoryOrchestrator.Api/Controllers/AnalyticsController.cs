using FactoryOrchestrator.Infrastructure.Persistence;
using Microsoft.AspNetCore.Mvc;

namespace FactoryOrchestrator.Api.Controllers;

[ApiController]
[Route("api/analytics")]
public class AnalyticsController(AnalyticsRepository analytics) : ControllerBase
{
    /// <summary>
    /// Returns per-role agent invocation stats + run success rates.
    /// Pass days=0 for all-time data.
    /// </summary>
    [HttpGet("agents")]
    public async Task<IActionResult> GetAgentStats(
        [FromQuery] int days = 7,
        CancellationToken ct = default)
    {
        var agentStats = await analytics.GetAgentStatsAsync(days, ct);
        var runStats = await analytics.GetRunStatsAsync(days, ct);

        return Ok(new
        {
            days,
            agents = agentStats,
            runs = runStats,
        });
    }

    /// <summary>
    /// Returns operational metrics: queue depth, active runs, success rate,
    /// avg duration, retry counts, and a 7-day daily breakdown.
    /// </summary>
    [HttpGet("metrics")]
    public async Task<IActionResult> GetMetrics(CancellationToken ct = default)
    {
        var metrics = await analytics.GetOperationalMetricsAsync(ct);
        return Ok(metrics);
    }
}
