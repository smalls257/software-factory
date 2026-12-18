namespace FactoryOrchestrator.Core.Models;

/// <summary>Where a rerun of a task begins.</summary>
public enum RerunStart
{
    /// <summary>A fresh branch from main. Its first push replaces the work an earlier run saved.</summary>
    Main,
    /// <summary>The work an earlier run of the task pushed to its branch.</summary>
    SavedWork,
}
