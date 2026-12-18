using System.Globalization;
using System.Text.RegularExpressions;
using CSharpFunctionalExtensions;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>
/// What the orchestrator will believe about a kept sandbox a worker reports. The name is later spliced
/// into a DELETE on the PAT owner's account, so it is checked before it is stored and again before use.
/// </summary>
public static partial class KeptSandboxRules
{
    // The worker keeps for 24h; the margin absorbs clock skew without letting a bad report park a
    // record years out (which would also make a 404 look "not yet expired" forever).
    public static readonly TimeSpan MaxKeepWindow = TimeSpan.FromHours(48);

    [GeneratedRegex("^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")]
    private static partial Regex SafeSegment();

    public static bool IsSafePathSegment(string name) => SafeSegment().IsMatch(name);

    // Mirrors factory/agent_workspace/_codespaces_keep.py: the worker renames the Codespace's display
    // name to this, and it is the only run-bound identity a Codespace carries (its API name is GitHub's).
    public static string MarkerFor(Guid runId, DateTimeOffset expiresAt) =>
        $"kept-until-{expiresAt.UtcDateTime.ToString("yyyyMMdd'T'HHmmss'Z'", CultureInfo.InvariantCulture)}-{runId.ToString("D")[..8]}";

    public static UnitResult<string> CheckReported(string name, DateTimeOffset expiresAt, DateTimeOffset now)
    {
        if (!IsSafePathSegment(name))
            return UnitResult.Failure("kept_sandbox.name must be a Codespace name (letters, digits, '.', '_', '-')");
        return expiresAt - now > MaxKeepWindow
            ? UnitResult.Failure($"kept_sandbox.expires_at must be within {MaxKeepWindow.TotalHours:0} hours of now")
            : UnitResult.Success<string>();
    }
}
