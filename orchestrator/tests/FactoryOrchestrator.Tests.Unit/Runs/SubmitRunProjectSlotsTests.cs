using System.Text.Json;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Runs;

public class SubmitRunProjectSlotsTests
{
    private readonly InMemoryRuns _runs = new();
    private readonly KnownLoopsPinResolver _pins = new();
    private readonly Dictionary<Guid, FactoryTask> _storedTasks = [];

    private (SubmitRunHandler Sut, Project Project) BuildPipeline(
        string? defaultLoopRef = "delivery_pipeline@1",
        Dictionary<string, object?>? slotOverrides = null)
    {
        var project = new Project
        {
            Id = Guid.NewGuid(),
            Name = "payments-service",
            DefaultLoopRef = defaultLoopRef,
            SlotOverrides = slotOverrides ?? new Dictionary<string, object?>
            {
                ["stack"] = "python",
                ["deploy_workflow"] = "payments-ecs-deploy.yml",
                ["prod_health_url"] = "https://pay.prod.internal/health",
            },
            Repos = [new ProjectRepo { Repo = "org/payments", RepoUrl = "https://github.com/org/payments.git" }],
        };

        var projects = MethodStub.Of<IProjectRepository>(
            ("GetByNameAsync", (string name, CancellationToken ct) =>
                name == project.Name ? Maybe.From(project) : Maybe<Project>.None),
            ("GetByIdAsync", (Guid id, CancellationToken ct) =>
                id == project.Id ? Maybe.From(project) : Maybe<Project>.None));
        var taskRepo = MethodStub.Of<ITaskRepository>(
            ("GetByIdAsync", (Guid id, CancellationToken ct) =>
                _storedTasks.TryGetValue(id, out var t) ? Maybe.From(t) : Maybe<FactoryTask>.None));
        var taskClaim = MethodStub.Of<ITaskClaim>(
            ("TryCreateAsync", (FactoryTask t, CancellationToken ct) => _storedTasks.TryAdd(t.Id, t)));
        var queue = MethodStub.Of<ITaskQueue>();
        var runTasks = new SubmittedRunTasks(projects, taskRepo, taskClaim, queue, NullLogger<SubmittedRunTasks>.Instance);
        var control = new InMemoryRunControl(_runs);

        var sut = SubmitRunHandlerFactory.Create(projects, runTasks, _pins, control, _runs);
        return (sut, project);
    }

    [Fact]
    public async Task OmittedLoop_UsesProjectDefaultLoopRef_AndMergesProjectSlotsIntoPinAndTask()
    {
        var (sut, _) = BuildPipeline();
        _pins.Teach("delivery_pipeline@1");

        var req = new SubmitRunRequest(
            Project: "payments-service",
            TaskId: null,
            Task: "PAY-412: Add UNIQUE index on webhook_events",
            Repo: "org/payments",
            Loop: null,
            Params: null);

        var result = await sut.HandleAsync(req, CancellationToken.None);

        Assert.True(result.IsSuccess);
        var cut = Assert.Single(_pins.Cuts);
        Assert.Equal("delivery_pipeline@1", cut.Loop);
        Assert.Equal("python", cut.Params["stack"]);
        Assert.Equal("payments-ecs-deploy.yml", cut.Params["deploy_workflow"]);

        var task = _storedTasks[result.Value.TaskId];
        Assert.Equal("delivery_pipeline@1", task.LoopRef);
        Assert.NotNull(task.LoopParamsJson);
        Assert.Contains("\"stack\":\"python\"", task.LoopParamsJson);
    }

    [Fact]
    public async Task ExplicitCallerParams_OverrideProjectSlotOverrides_WhileInheritingUnspecifiedSlots()
    {
        var (sut, _) = BuildPipeline();
        _pins.Teach("feature_pr@2");

        var req = new SubmitRunRequest(
            Project: "payments-service",
            TaskId: null,
            Task: "Override stack slot",
            Repo: "org/payments",
            Loop: "feature_pr@2",
            Params: new Dictionary<string, object?>
            {
                ["stack"] = "dotnet",
                ["custom_flag"] = true,
            });

        var result = await sut.HandleAsync(req, CancellationToken.None);

        Assert.True(result.IsSuccess);
        var cut = Assert.Single(_pins.Cuts);
        Assert.Equal("feature_pr@2", cut.Loop);
        Assert.Equal("dotnet", cut.Params["stack"]);
        Assert.Equal("payments-ecs-deploy.yml", cut.Params["deploy_workflow"]);
        Assert.Equal(true, cut.Params["custom_flag"]);

        var task = _storedTasks[result.Value.TaskId];
        Assert.Equal("feature_pr@2", task.LoopRef);
        Assert.Contains("\"stack\":\"dotnet\"", task.LoopParamsJson);
        Assert.Contains("\"deploy_workflow\":\"payments-ecs-deploy.yml\"", task.LoopParamsJson);
    }

    [Fact]
    public async Task OmittedLoop_WithNoProjectDefaultLoop_ReturnsInvalidSubmissionWithoutWritingTask()
    {
        var (sut, _) = BuildPipeline(defaultLoopRef: null);

        var req = new SubmitRunRequest("payments-service", null, "No loop anywhere", "org/payments");

        var result = await sut.HandleAsync(req, CancellationToken.None);

        Assert.True(result.IsFailure);
        Assert.Equal(SubmitRunError.InvalidSubmission, result.Error);
        Assert.Empty(_storedTasks);
        Assert.Empty(_runs.Runs);
    }

    [Fact]
    public void DeserializingJsonWithOmittedLoop_ProducesNullLoopProperty()
    {
        const string json = """{"project":"payments-service","task":"fix bug","repo":"org/payments"}""";

        var req = JsonSerializer.Deserialize<SubmitRunRequest>(json)!;

        Assert.Equal("payments-service", req.Project);
        Assert.Null(req.Loop);
    }
}
