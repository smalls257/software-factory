using System.Text.RegularExpressions;

namespace FactoryOrchestrator.Core.Attachments;

public enum TriggerState { Active, Paused }

// Approval is a property of the attachment, not the Loop: the same Loop version can run
// unattended on one project and gated on another without publishing a second version.
public enum TriggerApproval { None, BeforeStart }

// No cancel_in_progress: cancelling a Loop mid-cycle can strand a branch or an open PR,
// a partial failure nothing records.
public enum TriggerConcurrency { Serialize, AllowParallel }

public sealed record TriggerPolicy(TriggerState State, TriggerApproval Approval, TriggerConcurrency Concurrency);

public sealed record ExactLoopRef(string Name, int Version)
{
    private static readonly Regex Shape = new(@"^(?<name>" + NamePattern + @")@(?<version>[0-9]+)\z", RegexOptions.Compiled);

    internal const string NamePattern = @"[A-Za-z0-9_.\-/]+";

    // Exact is what a Task, Run or Pin records. Floating to the newest version is spelled
    // name@latest and is LoopBinding's business -- it is resolved to one of these at run creation.
    public static bool TryParse(string raw, out ExactLoopRef parsed)
    {
        var match = Shape.Match(raw);
        if (match.Success && int.TryParse(match.Groups["version"].Value, out var version))
        {
            parsed = new ExactLoopRef(match.Groups["name"].Value, version);
            return true;
        }
        parsed = null!;
        return false;
    }

    public override string ToString() => $"{Name}@{Version}";
}

/// Where a project default or Trigger points: one pinned version (name@N), or whichever version
/// is newest when a run is created (name@latest). A Trigger floats only when the owner chose
/// @latest -- pinned stays the default so an unattended Trigger never changes silently.
public sealed record LoopBinding(string Name, int? PinnedVersion)
{
    private const string Newest = "latest";
    private static readonly Regex NewestShape = new(@"^(?<name>" + ExactLoopRef.NamePattern + ")@" + Newest + @"\z", RegexOptions.Compiled);

    public bool FollowsNewest => PinnedVersion is null;

    public static bool TryParse(string? raw, out LoopBinding parsed)
    {
        parsed = null!;
        if (string.IsNullOrWhiteSpace(raw))
            return false;
        if (ExactLoopRef.TryParse(raw, out var exact))
            parsed = new LoopBinding(exact.Name, exact.Version);
        else if (NewestShape.Match(raw) is { Success: true } match)
            parsed = new LoopBinding(match.Groups["name"].Value, null);
        return parsed is not null;
    }

    public ExactLoopRef ResolveTo(int newestVersion) => new(Name, PinnedVersion ?? newestVersion);

    public override string ToString() => $"{Name}@{(PinnedVersion?.ToString() ?? Newest)}";
}

public sealed record Trigger(
    Guid Id,
    Guid ProjectId,
    string Name,
    string LoopRef,
    string Repo,
    IReadOnlyDictionary<string, TriggerBinding> Bindings,
    FiringSpec Firing,
    TriggerState State,
    TriggerApproval Approval,
    TriggerConcurrency Concurrency,
    DateTime CreatedAt,
    DateTime UpdatedAt)
{
    public TriggerPolicy Policy => new(State, Approval, Concurrency);
    public IReadOnlySet<string> RequiredEventFields => TriggerBindings.EventFieldsUsed(Bindings);

    // One rule for manual and event firings: a blank value binds a param no better than an
    // absent one, so both count as missing.
    public IReadOnlyList<string> UnboundEventFields(IReadOnlyDictionary<string, string> fields) =>
        RequiredEventFields.Where(f => string.IsNullOrWhiteSpace(fields.GetValueOrDefault(f))).OrderBy(f => f).ToList();
}
