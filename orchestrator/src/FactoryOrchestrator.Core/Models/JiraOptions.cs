namespace FactoryOrchestrator.Core.Models;

public sealed record JiraOptions
{
    public bool Enabled { get; init; }
    public string BaseUrl { get; init; } = string.Empty;
    public string Email { get; init; } = string.Empty;
    public string ProjectKey { get; init; } = string.Empty;
    public IReadOnlyDictionary<string, string> IssueTypeMapping { get; init; } = new Dictionary<string, string>();
}
