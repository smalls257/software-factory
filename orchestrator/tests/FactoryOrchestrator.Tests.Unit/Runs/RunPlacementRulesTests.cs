using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Infrastructure.Persistence;
using System.Text.RegularExpressions;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class RunPlacementRulesTests
{
    private static readonly Dictionary<string, string> Seeded = SeededSettings();

    // The seed rows are read out of the migration SQL itself, so these tests fail if the
    // seeded defaults ever differ from the decided ones.
    private static Dictionary<string, string> SeededSettings() =>
        Regex.Matches(Migrations.SeedPlacementSettingsSql, @"\('([^']+)', '([^']*)'\)")
            .ToDictionary(m => m.Groups[1].Value, m => m.Groups[2].Value);

    private static PlacementRequest Ask(
        string? mode = null, string? engine = null, string? projectEngine = null, string project = "acme") =>
        new(mode, engine, projectEngine, project);

    private static RunPlacement Decide(PlacementRequest request, Dictionary<string, string>? settings = null) =>
        RunPlacementRules.Decide(request, PlatformPlacementSettings.From(settings ?? Seeded)).Value;

    [Theory]
    [InlineData("docker", "pi")]
    [InlineData("local", "cli")]
    [InlineData("codespaces", "cli")]
    public void The_seeded_platform_default_for_each_sandbox_mode_is_the_decided_engine(string mode, string engine)
    {
        var placement = Decide(Ask(mode));

        Assert.Equal((mode, engine, PlacementSource.PlatformDefault), (placement.SandboxMode, placement.Engine, placement.EngineSource));
    }

    [Theory]
    [InlineData("pi", "cli", "pi", PlacementSource.Run)]
    [InlineData(null, "pi", "pi", PlacementSource.Project)]
    [InlineData(null, null, "cli", PlacementSource.PlatformDefault)]
    [InlineData("  CLI ", "pi", "cli", PlacementSource.Run)]
    public void The_run_beats_the_project_which_beats_the_platform_default(
        string? run, string? project, string expected, PlacementSource source)
    {
        var placement = Decide(Ask("local", run, project));

        Assert.Equal((expected, source), (placement.Engine, placement.EngineSource));
    }

    [Theory]
    [InlineData("local", null, "local")]
    [InlineData(" Codespaces ", null, "codespaces")]
    [InlineData(null, "Docker", "docker")]
    public void The_request_names_the_sandbox_mode_else_the_platform_setting_does(string? requested, string? stored, string expected)
    {
        var settings = new Dictionary<string, string>(Seeded);
        if (stored is not null) settings["sandbox.default_mode"] = stored;

        Assert.Equal(expected, Decide(Ask(requested), settings).SandboxMode);
    }

    [Fact]
    public void The_sandbox_mode_decides_which_platform_default_engine_applies()
    {
        var settings = new Dictionary<string, string>(Seeded) { ["engine.default.local"] = "pi" };

        Assert.Equal("pi", Decide(Ask("local"), settings).Engine);
        Assert.Equal("pi", Decide(Ask("docker"), settings).Engine);
        Assert.Equal("cli", Decide(Ask("codespaces"), settings).Engine);
    }

    [Fact]
    public void No_engine_at_any_level_is_EngineNotChosen_and_names_the_setting_to_fill()
    {
        var settings = new Dictionary<string, string>(Seeded);
        settings.Remove("engine.default.local");

        var failure = RunPlacementRules.Decide(Ask("local"), PlatformPlacementSettings.From(settings)).Error;

        Assert.Equal(SubmitRunError.EngineNotChosen, failure.Kind);
        Assert.Contains("engine.default.local", failure.Detail);
    }

    [Fact]
    public void A_blank_platform_default_is_not_a_default()
    {
        var settings = new Dictionary<string, string>(Seeded) { ["engine.default.docker"] = "  " };

        var failure = RunPlacementRules.Decide(Ask("docker"), PlatformPlacementSettings.From(settings)).Error;

        Assert.Equal(SubmitRunError.EngineNotChosen, failure.Kind);
    }

    [Theory]
    [InlineData("fargate", null)]
    [InlineData("docker", "gpt")]
    public void An_unknown_mode_or_engine_is_PlacementInvalid(string mode, string? engine)
    {
        var failure = RunPlacementRules.Decide(Ask(mode, engine), PlatformPlacementSettings.From(Seeded)).Error;

        Assert.Equal(SubmitRunError.PlacementInvalid, failure.Kind);
        Assert.Contains(engine ?? mode, failure.Detail);
    }

    [Fact]
    public void A_stale_project_default_is_refused_and_says_it_came_from_the_project()
    {
        var failure = RunPlacementRules.Decide(Ask("docker", projectEngine: "retired"), PlatformPlacementSettings.From(Seeded)).Error;

        Assert.Equal(SubmitRunError.PlacementInvalid, failure.Kind);
        Assert.Contains("project default", failure.Detail);
    }

    [Fact]
    public void An_engine_the_catalog_gains_needs_no_code_change()
    {
        var settings = new Dictionary<string, string>(Seeded) { ["engine.label.third"] = "Third" };

        Assert.Equal("third", Decide(Ask("docker", "third"), settings).Engine);
    }

    [Fact]
    public void With_no_sandbox_mode_anywhere_the_run_is_refused_not_guessed()
    {
        var settings = new Dictionary<string, string>(Seeded);
        settings.Remove("sandbox.default_mode");

        var failure = RunPlacementRules.Decide(Ask(), PlatformPlacementSettings.From(settings)).Error;

        Assert.Equal(SubmitRunError.PlacementInvalid, failure.Kind);
    }

    [Fact]
    public async Task The_resolver_reads_the_defaults_from_the_settings_store()
    {
        var resolver = new RunPlacementResolver(new InMemorySettings(Seeded));

        var placement = (await resolver.ResolveAsync(Ask("codespaces"), CancellationToken.None)).Value;

        Assert.Equal(("codespaces", "cli"), (placement.SandboxMode, placement.Engine));
    }

    [Fact]
    public void Placement_is_stamped_over_whatever_the_params_said()
    {
        var stamped = new RunPlacement("local", "cli", PlacementSource.Run)
            .ApplyTo(new Dictionary<string, object?> { ["engine"] = "stale", ["depth"] = 3 });

        Assert.Equal(("local", "cli", 3), (stamped["sandbox_mode"], stamped["engine"], stamped["depth"]));
    }

    private sealed class InMemorySettings(Dictionary<string, string> rows) : IFactorySettingsRepository
    {
        public Task<string?> GetAsync(string key, CancellationToken ct = default) =>
            Task.FromResult(rows.GetValueOrDefault(key));
        public Task SetAsync(string key, string value, CancellationToken ct = default) { rows[key] = value; return Task.CompletedTask; }
        public Task<Dictionary<string, string>> GetAllAsync(CancellationToken ct = default) =>
            Task.FromResult(new Dictionary<string, string>(rows));
    }
}
