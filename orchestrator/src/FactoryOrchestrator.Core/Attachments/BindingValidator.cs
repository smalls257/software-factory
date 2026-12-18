using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Execution;

namespace FactoryOrchestrator.Core.Attachments;

public sealed record DeclaredParam(string Name, bool Required);

/// Create-time binding check. A bad binding must fail while the operator is present,
/// not when an unattended event fires minutes or days later.
public static class BindingValidator
{
    public static UnitResult<TriggerFailure> Validate(
        IReadOnlyList<DeclaredParam> declared, IReadOnlyDictionary<string, TriggerBinding> bindings, FiringSpec firing)
    {
        var problems = Unbound(declared, bindings)
            .Concat(Undeclared(declared, bindings))
            .Concat(KeepFlagNotLiteralBoolean(bindings))
            .Concat(UnsuppliedEventFields(bindings, firing))
            .ToList();
        return problems.Count == 0
            ? UnitResult.Success<TriggerFailure>()
            : UnitResult.Failure(new TriggerFailure(TriggerError.BindingInvalid, string.Join("; ", problems)));
    }

    private static IEnumerable<string> Unbound(IReadOnlyList<DeclaredParam> declared, IReadOnlyDictionary<string, TriggerBinding> bindings) =>
        declared.Where(p => p.Required && !bindings.ContainsKey(p.Name)).Select(p => $"required param '{p.Name}' is not bound");

    // A Loop may not declare these slots (the registry refuses them at publish so a version cannot
    // freeze where it runs or whether its failed sandbox is kept), yet a trigger submits the run, and
    // PlacementRequestFor reads them from its params. These choices belong to the run, so a trigger
    // may bind them undeclared.
    private static readonly IReadOnlySet<string> PlacementOwnedByRun =
        new HashSet<string> { PlacementParams.SandboxMode, PlacementParams.Engine, PlacementParams.KeepSandboxOnFailure };

    private static IEnumerable<string> Undeclared(IReadOnlyList<DeclaredParam> declared, IReadOnlyDictionary<string, TriggerBinding> bindings) =>
        bindings.Keys.Where(k => !PlacementOwnedByRun.Contains(k) && declared.All(p => p.Name != k)).Select(k => $"'{k}' is not a param of this loop version");

    // Whether a failed run's sandbox stays alive on the owner's account is the operator's call. A
    // from_event binding would hand it to whoever writes the event (an issue title), and a non-boolean
    // would only surface after a real failure, when the sandbox is already scheduled for deletion.
    private static IEnumerable<string> KeepFlagNotLiteralBoolean(IReadOnlyDictionary<string, TriggerBinding> bindings) =>
        bindings.TryGetValue(PlacementParams.KeepSandboxOnFailure, out var keep) && keep is not TriggerBinding.Literal
        { Value.ValueKind: JsonValueKind.True or JsonValueKind.False }
            ? [$"'{PlacementParams.KeepSandboxOnFailure}' must be bound to a literal true or false, not an event field or text"]
            : [];

    // A manual Trigger has no event record; its from_event fields arrive as event_fields at
    // fire time and are checked there, so only event-fired Triggers are checked here.
    private static IEnumerable<string> UnsuppliedEventFields(IReadOnlyDictionary<string, TriggerBinding> bindings, FiringSpec firing) =>
        firing is FiringSpec.Manual
            ? []
            : TriggerBindings.EventFieldsUsed(bindings).Where(f => !firing.SuppliedFields.Contains(f))
                .Select(f => $"event '{firing.EventKind}' does not supply field '{f}'");
}
