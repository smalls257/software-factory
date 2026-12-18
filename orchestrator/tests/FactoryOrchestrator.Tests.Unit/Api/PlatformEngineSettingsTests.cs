using FactoryOrchestrator.Api.Controllers;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Infrastructure.Persistence;
using System.Text.RegularExpressions;

namespace FactoryOrchestrator.Tests.Unit.Api;

public class PlatformEngineSettingsTests
{
    private static Dictionary<string, string> Seeded() =>
        Regex.Matches(Migrations.SeedPlacementSettingsSql, @"\('([^']+)', '([^']*)'\)")
            .ToDictionary(m => m.Groups[1].Value, m => m.Groups[2].Value);

    [Fact]
    public void The_platform_response_reports_the_stored_default_engines_and_the_engine_options()
    {
        var response = SettingsMapper.BuildPlatformResponse(Seeded());

        Assert.Equal(("pi", "cli", "cli"), (response.DefaultEngines.Docker, response.DefaultEngines.Local, response.DefaultEngines.Codespaces));
        Assert.Equal(["cli", "pi"], response.Engines.Select(e => e.Id));
        Assert.All(response.Engines, e => Assert.False(string.IsNullOrWhiteSpace(e.Label)));
    }

    [Fact]
    public void A_missing_default_row_reads_as_empty_not_as_a_code_default()
    {
        var response = SettingsMapper.BuildPlatformResponse(new Dictionary<string, string>());

        Assert.Equal("", response.DefaultEngines.Local);
        Assert.Empty(response.Engines);
    }

    [Fact]
    public void A_default_naming_an_engine_the_platform_does_not_offer_is_refused_with_the_options()
    {
        var refusal = SettingsMapper.ValidateDefaultEngines(new DefaultEngines(Local: "gpt"), Seeded());

        Assert.Contains("gpt", refusal);
        Assert.Contains("cli, pi", refusal);
        Assert.Null(SettingsMapper.ValidateDefaultEngines(new DefaultEngines(Local: "PI"), Seeded()));
    }

    [Fact]
    public void Only_the_modes_the_request_names_are_written()
    {
        var written = SettingsMapper.RequestedByMode(new DefaultEngines(Docker: " CLI ", Codespaces: null)).ToList();

        Assert.Equal([("docker", "cli")], written);
    }

    [Theory]
    [InlineData(SubmitRunError.EngineNotChosen)]
    [InlineData(SubmitRunError.PlacementInvalid)]
    public void Placement_refusals_map_to_422_with_their_detail(SubmitRunError kind)
    {
        var result = SubmitRunErrorHttpMapper.ToActionResult(new SubmitRunFailure(kind, "why"));

        Assert.Equal(422, result.StatusCode);
        Assert.Contains("why", result.Value!.ToString());
    }
}
