using Xunit;

namespace CalcFixture;

public class CalcTests
{
    [Fact]
    public void Add_ReturnsTheSum() => Assert.Equal(5, Calc.Add(2, 3));

    [Fact]
    public void Add_HandlesNegatives() => Assert.Equal(-1, Calc.Add(2, -3));

    [Fact]
    public void Add_HandlesZero() => Assert.Equal(7, Calc.Add(7, 0));
}
