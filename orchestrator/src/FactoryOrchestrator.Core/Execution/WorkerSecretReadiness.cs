using System.Text.RegularExpressions;
using CSharpFunctionalExtensions;

namespace FactoryOrchestrator.Core.Execution;

/// <summary>
/// What one worker says it can satisfy: secret NAMES only. Values live on the worker, never here
/// (Infected Core if the control plane ever held them). <see cref="Validate"/> is the gate that keeps
/// a mis-sent value out of the table: errors name the position, never the offending text.
/// </summary>
public sealed partial record WorkerSecretReadiness(
    string WorkerId,
    IReadOnlyList<string> SecretNames,
    string? GitHubMode,
    IReadOnlyList<string> Sources,
    DateTimeOffset ReportedAt)
{
    public const int MaxNames = 256;

    // Same grammar as factory/secrets/reference.py SECRET_NAME; names are case-insensitive, stored lowercase.
    [GeneratedRegex("^[A-Za-z][A-Za-z0-9_]{0,63}$")]
    private static partial Regex NameGrammar();

    // Mirrors the Python token prefixes. An unseparated 32+ char alphanumeric blob with a digit is a key, not a name.
    [GeneratedRegex("^(ghp_|github_pat_|gho_|sk-|AKIA|xox[abp]-)|^(?=.*[0-9])(?=.*[A-Za-z])[A-Za-z0-9]{32,}$")]
    private static partial Regex TokenShape();

    public static Result<WorkerSecretReadiness> Validate(
        string? workerId, IReadOnlyList<string>? secretNames, string? githubMode,
        IReadOnlyList<string>? sources, DateTimeOffset reportedAt)
    {
        if (string.IsNullOrWhiteSpace(workerId)) return Result.Failure<WorkerSecretReadiness>("worker_id is required");
        var names = secretNames ?? [];
        if (names.Count > MaxNames) return Result.Failure<WorkerSecretReadiness>($"at most {MaxNames} secret names may be reported");
        var invalidAt = IndexOfInvalidName(names);
        if (invalidAt >= 0) return Result.Failure<WorkerSecretReadiness>($"secret name #{invalidAt + 1} is not a valid name");
        var canonical = names.Select(n => n.ToLowerInvariant()).Distinct().ToList();
        return new WorkerSecretReadiness(workerId, canonical, githubMode, sources ?? [], reportedAt);
    }

    private static int IndexOfInvalidName(IReadOnlyList<string> names)
    {
        for (var i = 0; i < names.Count; i++)
            if (!NameGrammar().IsMatch(names[i]) || TokenShape().IsMatch(names[i])) return i;
        return -1;
    }
}
