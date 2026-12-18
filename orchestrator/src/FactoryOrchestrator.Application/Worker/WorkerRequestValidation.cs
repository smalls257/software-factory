using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Application.Worker;

/// <summary>
/// Rejects empty required identifiers at the application boundary; JSON payload structure is
/// owned by the HTTP mapper and persistence adapters, not parsed in Application (ORCH-APP-R008).
/// </summary>
internal static class WorkerRequestValidation
{
    public static LeaseFailure? Invalid(string detail) => new(LeaseFailureKind.InvalidRequest, detail);

    public static LeaseFailure? RequireText(string fieldName, string? value) =>
        string.IsNullOrWhiteSpace(value) ? Invalid($"{fieldName} is required") : null;
}
