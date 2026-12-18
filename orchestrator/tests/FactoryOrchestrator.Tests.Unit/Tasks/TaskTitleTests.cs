using FactoryOrchestrator.Application.Tasks;

namespace FactoryOrchestrator.Tests.Unit.Tasks;

public class TaskTitleTests
{
    [Fact]
    public void IssueDescription_UsesTheIssueTitleOnly_NotTheBody()
    {
        var description = "#4: Tests delete the developer's data/ folder\n\nThe teardown in `tests/test_database.py` removes it.";
        Assert.Equal("Tests delete the developer's data/ folder", TaskTitle.FromDescription(description));
    }

    [Fact]
    public void LongFirstLine_IsCutWithAnEllipsis()
    {
        var title = TaskTitle.FromDescription(new string('a', 200));
        Assert.Equal(TaskTitle.MaxLength, title.Length);
        Assert.EndsWith("…", title);
    }

    [Fact]
    public void PlainDescription_IsItsFirstLine()
    {
        Assert.Equal("Add a button", TaskTitle.FromDescription("Add a button\nwith detail"));
    }
}
