namespace FactoryOrchestrator.Api.Controllers;

public record ChatRequest(string Message);
public record SaveMemoryRequest(string Content, string? AgentRole = null, string? Category = null);
public record SubmitAgentResponseRequest(string Response, string? MetadataJson = null);
