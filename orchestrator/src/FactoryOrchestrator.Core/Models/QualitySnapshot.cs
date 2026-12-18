namespace FactoryOrchestrator.Core.Models;

public record QualitySnapshot
{
    public Guid Id { get; init; }
    public Guid RunId { get; init; }
    public Guid TaskId { get; init; }
    public Guid? ProjectId { get; init; }
    public string Repo { get; init; } = "";
    public double OverallScore { get; init; }
    public double AvgComplexity { get; init; }
    public double MaxComplexity { get; init; }
    public double MaintainabilityIndex { get; init; }
    public int TotalViolations { get; init; }
    public string Violations { get; init; } = "[]";
    public int FilesAnalyzed { get; init; }
    public DateTime CreatedAt { get; init; }
}
