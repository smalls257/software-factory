namespace FactoryOrchestrator.Api.Controllers;

public sealed record CreateAgentsMdPrRequest(string Content, string? Sha = null);

public sealed record OpenIssueRequest(
    string Title,
    string Body,
    IReadOnlyList<string>? Labels = null);

public sealed record CreateArtifactPrRequest(
    string Path,
    string Content,
    string? CommitMessage = null,
    string? PrTitle = null,
    string? PrBody = null,
    string? BranchPrefix = null,
    string? Sha = null);

public sealed record CreateArtifactPrResponse(
    string PrUrl,
    string Branch,
    string Path);
