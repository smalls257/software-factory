using Xunit;

namespace CalcFixture;

public class CalcTests
{
    // Planted bug: the expected sum is wrong, so the test step must fail.
    [Fact]
    public void Add_ReturnsTheSum() => Assert.Equal(6, Calc.Add(2, 3));
}
