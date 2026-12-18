namespace FactoryOrchestrator.Core.Models;

public class SchedulerOptions
{
    public int MaxConcurrency { get; set; } = 2;
    public int MaxQueueDepth { get; set; } = 50;
    public int PollingIntervalSeconds { get; set; } = 2;
}
