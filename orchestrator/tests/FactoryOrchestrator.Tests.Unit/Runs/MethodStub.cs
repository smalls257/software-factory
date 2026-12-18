using System.Reflection;
using System.Runtime.ExceptionServices;
using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;

namespace FactoryOrchestrator.Tests.Unit.Runs;

/// <summary>
/// Implements only the interface methods a test gives behavior to; any other call fails loudly.
/// For wide interfaces owned by other slices (the task queue, task and project repositories), so
/// this file does not break each time one of them gains or loses a member the test never touches.
/// The handlers are state-backed closures, never call counters.
/// </summary>
internal class MethodStub : DispatchProxy
{
    private readonly Dictionary<string, Delegate> _behaviors = [];

    public static T Of<T>(params (string Method, Delegate Behavior)[] behaviors) where T : class
    {
        var proxy = Create<T, MethodStub>();
        foreach (var (method, behavior) in behaviors)
            ((MethodStub)(object)proxy)._behaviors[method] = behavior;
        return proxy;
    }

    protected override object? Invoke(MethodInfo? targetMethod, object?[]? args)
    {
        if (!_behaviors.TryGetValue(targetMethod!.Name, out var behavior))
            throw new NotSupportedException($"{targetMethod.Name} is not stubbed in this test");
        try
        {
            return Adapt(targetMethod.ReturnType, behavior.DynamicInvoke(args));
        }
        catch (TargetInvocationException ex)
        {
            ExceptionDispatchInfo.Capture(ex.InnerException!).Throw();
            throw;
        }
    }

    private static object? Adapt(Type returnType, object? result)
    {
        if (result is Task || returnType == typeof(void)) return result;
        if (returnType == typeof(Task)) return Task.CompletedTask;
        if (!returnType.IsGenericType || returnType.GetGenericTypeDefinition() != typeof(Task<>)) return result;
        return typeof(Task).GetMethod(nameof(Task.FromResult))!
            .MakeGenericMethod(returnType.GetGenericArguments()[0]).Invoke(null, [result]);
    }
}

/// A task queue that keeps each task's status and claim, so rewind ownership is asserted on the
/// state the handler leaves behind.
internal sealed class InMemoryTaskQueue
{
    public Dictionary<Guid, TaskClaimState> States { get; } = [];

    public ITaskQueue Queue => MethodStub.Of<ITaskQueue>(
        ("GetClaimStateAsync", (Guid id, CancellationToken ct) => States.TryGetValue(id, out var s) ? (TaskClaimState?)s : null),
        ("HandOverClaimAsync", (Guid id, Guid holder, Guid? from, Guid? to, CancellationToken ct) => HandOver(id, from, to)),
        ("TakeOverEndedTaskForRewindAsync", (Guid id, FactoryTaskStatus observed, Guid claim, CancellationToken ct) => TakeOverEnded(id, observed, claim)),
        ("RestoreAfterUnstartedRunAsync", (Guid id, FactoryTaskStatus prior, Guid claim, CancellationToken ct, DateTime? mark) => Restore(id, prior, claim)));

    public void Put(Guid taskId, FactoryTaskStatus status, Guid? claim) => States[taskId] = new TaskClaimState(status, claim);

    private bool HandOver(Guid id, Guid? from, Guid? to)
    {
        if (!States.TryGetValue(id, out var s) || s.Status != FactoryTaskStatus.Running || s.ClaimId != from) return false;
        States[id] = s with { ClaimId = to };
        return true;
    }

    private RewindReentry TakeOverEnded(Guid id, FactoryTaskStatus observed, Guid claim)
    {
        if (!States.TryGetValue(id, out var s) || s.Status != observed) return new RewindReentry(false, null);
        States[id] = new TaskClaimState(FactoryTaskStatus.Running, claim);
        return new RewindReentry(true, null);
    }

    private bool Restore(Guid id, FactoryTaskStatus prior, Guid claim)
    {
        if (!States.TryGetValue(id, out var s) || s.Status != FactoryTaskStatus.Running || s.ClaimId != claim) return false;
        States[id] = new TaskClaimState(prior, null);
        return true;
    }
}

internal static class RepositoryStubs
{
    public static ITaskRepository TasksById(params FactoryTask[] tasks) => MethodStub.Of<ITaskRepository>(
        ("GetByIdAsync", (Guid id, CancellationToken ct) => tasks.FirstOrDefault(t => t.Id == id) is { } t ? Maybe.From(t) : Maybe<FactoryTask>.None));

    public static IProjectRepository ProjectsByName(params Project[] projects) => MethodStub.Of<IProjectRepository>(
        ("GetByNameAsync", (string name, CancellationToken ct) => projects.FirstOrDefault(p => p.Name == name) is { } p ? Maybe.From(p) : Maybe<Project>.None));

    public static IProjectRepository ProjectsById(params Project[] projects) => MethodStub.Of<IProjectRepository>(
        ("GetByIdAsync", (Guid id, CancellationToken ct) => projects.FirstOrDefault(p => p.Id == id) is { } p ? Maybe.From(p) : Maybe<Project>.None));
}
