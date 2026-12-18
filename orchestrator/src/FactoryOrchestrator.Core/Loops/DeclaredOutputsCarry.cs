using FactoryOrchestrator.Core.Serialization;

namespace FactoryOrchestrator.Core.Loops;

/// <summary>
/// The cycle boundary's only merge: the names an author declared via
/// .outputs() are exactly what survives into cycle N+1, and everything else
/// resets.
///
/// A pin cycle carries only declared outputs, so no lifecycle-context merge is
/// involved; the JsonElement unboxing lives in Core.Serialization so every
/// caller shares one copy rather than two that can drift.
/// </summary>
public static class DeclaredOutputsCarry
{
    public static IReadOnlyDictionary<string, object?> Merge(
        IReadOnlyDictionary<string, object?> priorCarry,
        IReadOnlyDictionary<string, object?> cycleOutputs,
        IReadOnlyList<string> declaredNames)
    {
        var carry = new Dictionary<string, object?>();
        foreach (var name in declaredNames)
        {
            if (cycleOutputs.TryGetValue(name, out var fresh))
                // Unboxed here, not at the consumer: JSON deserialization hands
                // back JsonElement, and left boxed every `carry[name] as string`
                // downstream reads null without erroring.
                carry[name] = JsonElementUnboxer.Unbox(fresh);
            else if (priorCarry.TryGetValue(name, out var prior))
                // Absent is not null. A cycle that never touched this field must
                // not clear what the previous one carried -- writing null here
                // would turn "didn't touch it" into "cleared it", silently.
                carry[name] = prior;
        }
        return carry;
    }
}
