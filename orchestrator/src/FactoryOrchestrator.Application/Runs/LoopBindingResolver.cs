using CSharpFunctionalExtensions;
using FactoryOrchestrator.Core.Attachments;
using FactoryOrchestrator.Core.Interfaces;
using Microsoft.Extensions.Logging;

namespace FactoryOrchestrator.Application.Runs;

/// Turns a loop binding into the exact ref a run records. context-service's pin cut and every
/// Task, Run and Pin stay exact: name@latest never travels past this seam.
public interface ILoopBindingResolver
{
    Task<Result<string?, SubmitRunFailure>> ResolveAsync(string? loop, Guid runId, CancellationToken ct);
}

public sealed class LoopBindingResolver(ILoopRegistryClient registry, ILogger<LoopBindingResolver> logger) : ILoopBindingResolver
{
    public async Task<Result<string?, SubmitRunFailure>> ResolveAsync(string? loop, Guid runId, CancellationToken ct)
    {
        // Anything that is not name@latest (exact refs, odd spellings) passes through untouched:
        // the pin cut remains the one judge of whether a ref is usable.
        if (!LoopBinding.TryParse(loop, out var binding) || !binding.FollowsNewest)
            return loop;
        var newest = await NewestVersionAsync(binding, ct);
        if (newest.IsFailure)
            return Result.Failure<string?, SubmitRunFailure>(newest.Error);
        var exact = binding.ResolveTo(newest.Value);
        logger.LogInformation("Resolved {LoopBinding} to {ExactLoopRef} for run {RunId}", binding, exact, runId);
        return exact.ToString();
    }

    private async Task<Result<int, SubmitRunFailure>> NewestVersionAsync(LoopBinding binding, CancellationToken ct)
    {
        try
        {
            var newest = await registry.GetVersionAsync(binding.Name, null, ct);
            return newest.HasValue ? newest.Value.Version : Failure(SubmitRunError.LoopHasNoPublishedVersion,
                $"loop {binding.Name} has no published version, so {binding} cannot be resolved");
        }
        catch (UnsupportedLoopVersionException ex)
        {
            return Failure(SubmitRunError.PinUnresolved, ex.Message);
        }
        catch (Exception ex) when (IsRegistryOutage(ex, ct))
        {
            return Failure(SubmitRunError.PinStoreUnavailable, $"loop registry unavailable resolving {binding}: {ex.Message}");
        }
    }

    // A timeout surfaces as TaskCanceledException with the caller's token still live; a caller
    // who really cancelled must keep propagating.
    private static bool IsRegistryOutage(Exception ex, CancellationToken ct) => ex switch
    {
        HttpRequestException or System.Text.Json.JsonException or InvalidOperationException => true,
        TaskCanceledException => !ct.IsCancellationRequested,
        _ => false,
    };

    private static Result<int, SubmitRunFailure> Failure(SubmitRunError kind, string detail) =>
        Result.Failure<int, SubmitRunFailure>(new SubmitRunFailure(kind, detail));
}
