namespace FactoryOrchestrator.Core.Attachments;

/// <summary>
/// Who may start an agent run by writing text on GitHub. Issue and PR text becomes the agent's
/// instructions, so an unvetted author is a prompt-injection channel into a run that holds repo
/// credentials. The rule lives in code, not in the prompt, because a prompt cannot refuse itself.
/// </summary>
public static class AuthorTrust
{
    // GitHub's author_association for people with a standing relationship to the repo. CONTRIBUTOR,
    // FIRST_TIMER, FIRST_TIME_CONTRIBUTOR, MANNEQUIN and NONE are anyone who has ever opened a PR.
    private static readonly HashSet<string> TrustedAssociations = new(StringComparer.OrdinalIgnoreCase)
        { "OWNER", "MEMBER", "COLLABORATOR" };

    /// <summary>Why this author may not fire, or null when they may.</summary>
    /// <param name="allowedAuthors">An explicit login list on the trigger. When set it replaces the
    /// association default, so an operator can narrow to named people or admit a known contributor.</param>
    public static string? UntrustedReason(string login, string association, IReadOnlyList<string>? allowedAuthors)
    {
        if (allowedAuthors is { Count: > 0 })
            return Listed(login, allowedAuthors) ? null : $"author '{Shown(login)}' is not in the trigger's allowed_authors";
        return TrustedAssociations.Contains(association)
            ? null
            : $"author '{Shown(login)}' has association '{Shown(association)}'; only OWNER, MEMBER or COLLABORATOR may start a run";
    }

    public static bool IsTrustedAssociation(string association) => TrustedAssociations.Contains(association);

    private static bool Listed(string login, IReadOnlyList<string> allowed) =>
        allowed.Any(a => string.Equals(a, login, StringComparison.OrdinalIgnoreCase));

    private static string Shown(string value) => string.IsNullOrWhiteSpace(value) ? "unknown" : value;
}
