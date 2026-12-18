namespace FactoryOrchestrator.Core.Attachments;

/// <summary>
/// Pure 5-field cron expression parser and UTC/timezone evaluator (Buffer: no I/O or external cron library).
/// Prevents invalid or mis-timed schedules from silently firing or failing at runtime.
/// </summary>
public static class CronScheduleMatcher
{
    public static bool IsValid(string? expression, string? timezone = null) =>
        TryParse(expression, out _) && TryResolveTimeZone(timezone, out _);

    public static bool Matches(string? expression, DateTime utcNow, string? timezone = null)
    {
        if (!TryParse(expression, out var fields) || !TryResolveTimeZone(timezone, out var tz))
            return false;
        var utc = utcNow.Kind == DateTimeKind.Utc ? utcNow : DateTime.SpecifyKind(utcNow, DateTimeKind.Utc);
        var local = TimeZoneInfo.ConvertTimeFromUtc(utc, tz);
        return MatchesTime(fields, local) && MatchesDay(fields, local);
    }

    private static bool MatchesTime(CronFields f, DateTime local) =>
        f.Minutes.Contains(local.Minute) && f.Hours.Contains(local.Hour) && f.Months.Contains(local.Month);

    private static bool MatchesDay(CronFields f, DateTime local)
    {
        var dow = (int)local.DayOfWeek;
        return !f.DomWildcard && !f.DowWildcard
            ? f.DaysOfMonth.Contains(local.Day) || f.DaysOfWeek.Contains(dow)
            : f.DaysOfMonth.Contains(local.Day) && f.DaysOfWeek.Contains(dow);
    }

    private sealed record CronFields(
        HashSet<int> Minutes, HashSet<int> Hours, HashSet<int> DaysOfMonth,
        HashSet<int> Months, HashSet<int> DaysOfWeek, bool DomWildcard, bool DowWildcard);

    private static string ExpandAlias(string expr) => expr.Trim().ToLowerInvariant() switch
    {
        "@yearly" or "@annually" => "0 0 1 1 *",
        "@monthly" => "0 0 1 * *",
        "@weekly" => "0 0 * * 0",
        "@daily" or "@midnight" => "0 0 * * *",
        "@hourly" => "0 * * * *",
        var raw => raw,
    };

    private static bool TryParse(string? expression, out CronFields parsed)
    {
        parsed = null!;
        if (string.IsNullOrWhiteSpace(expression)) return false;
        var parts = ExpandAlias(expression).Split(' ', StringSplitOptions.RemoveEmptyEntries);
        if (parts.Length != 5 || !TryParseAllFields(parts, out var sets)) return false;
        parsed = new CronFields(sets[0], sets[1], sets[2], sets[3], sets[4], parts[2] == "*", parts[4] == "*");
        return true;
    }

    private static bool TryParseAllFields(string[] parts, out HashSet<int>[] sets)
    {
        sets = new HashSet<int>[5];
        (int Min, int Max, bool Wrap)[] bounds = [(0, 59, false), (0, 23, false), (1, 31, false), (1, 12, false), (0, 7, true)];
        for (var i = 0; i < 5; i++)
            if (!TryParseField(parts[i], bounds[i].Min, bounds[i].Max, bounds[i].Wrap, out sets[i]))
                return false;
        return true;
    }

    private static bool TryParseField(string token, int min, int max, bool wrapSunday, out HashSet<int> values)
    {
        values = [];
        foreach (var part in token.Split(','))
            if (!TryParseSegment(part, min, max, wrapSunday, values))
                return false;
        return values.Count > 0;
    }

    private static bool TryParseSegment(string segment, int min, int max, bool wrapSunday, HashSet<int> values)
    {
        var slash = segment.Split('/');
        if (slash.Length > 2) return false;
        var step = 1;
        if (slash.Length == 2 && (!int.TryParse(slash[1], out step) || step <= 0)) return false;
        if (!TryResolveRange(slash[0], min, max, slash.Length == 2, out var start, out var end)) return false;
        for (var v = start; v <= end; v += step)
            values.Add(wrapSunday && v == 7 ? 0 : v);
        return true;
    }

    private static bool TryResolveRange(string range, int min, int max, bool hasStep, out int start, out int end)
    {
        start = end = 0;
        if (range == "*") { start = min; end = max; return true; }
        var dash = range.Split('-');
        return dash.Length switch
        {
            1 => TryParseSingle(dash[0], min, max, hasStep, out start, out end),
            2 => TryParseBounds(dash[0], dash[1], min, max, out start, out end),
            _ => false,
        };
    }

    private static bool TryParseSingle(string raw, int min, int max, bool hasStep, out int start, out int end)
    {
        end = 0;
        if (!int.TryParse(raw, out start) || start < min || start > max) return false;
        end = hasStep ? max : start;
        return true;
    }

    private static bool TryParseBounds(string rawStart, string rawEnd, int min, int max, out int start, out int end)
    {
        end = 0;
        return int.TryParse(rawStart, out start) && int.TryParse(rawEnd, out end) && start >= min && end <= max && start <= end;
    }

    private static bool TryResolveTimeZone(string? timezone, out TimeZoneInfo tz)
    {
        if (string.IsNullOrWhiteSpace(timezone)) { tz = TimeZoneInfo.Utc; return true; }
        return TimeZoneInfo.TryFindSystemTimeZoneById(timezone.Trim(), out tz!);
    }
}
