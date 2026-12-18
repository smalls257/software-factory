using System.Text.Json.Serialization;
using FactoryOrchestrator.Core.Serialization;

namespace FactoryOrchestrator.Core.Models;

// Phase identifier wrapped in a value type so the compiler enforces "this string
// is a phase name." Eliminates raw-string confusion between phase name, signal
// name, role name. Serializes as a JSON string and persists as a varchar column
// via the Dapper PhaseNameTypeHandler in DapperSetup. The JsonConverter lives
// outside Models/ because it owns parse-failure behavior, which Models forbids
// (see Core/AGENTS.md rule ORCH-CORE-R008).
[JsonConverter(typeof(PhaseNameJsonConverter))]
public readonly record struct PhaseName(string Value)
{
    public static implicit operator string(PhaseName name) => name.Value;
}
