using System.Text.RegularExpressions;

namespace FactoryOrchestrator.Application.Tasks;

/// <summary>
/// A task title is the first line of its description, not its first N characters. Issue runs
/// submit "#N: title" then a blank line then the issue body; cutting at a character count put
/// body text into the title. The body stays in Description.
/// </summary>
public static partial class TaskTitle
{
    public const int MaxLength = 80;

    [GeneratedRegex(@"^#\d+:\s*")]
    private static partial Regex IssuePrefix();

    public static string FromDescription(string description)
    {
        var firstLine = description.Split('\n', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries)
            .FirstOrDefault() ?? string.Empty;
        var title = IssuePrefix().Replace(firstLine, string.Empty);
        return title.Length <= MaxLength ? title : title[..(MaxLength - 1)].TrimEnd() + "…";
    }
}
