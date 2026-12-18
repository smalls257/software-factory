using FactoryOrchestrator.Application.Runs;
using FactoryOrchestrator.Core.Execution;
using FactoryOrchestrator.Core.Models;
using FactoryOrchestrator.Tests.Unit.Runs;
using Mediator;
using Microsoft.Extensions.Logging.Abstractions;

namespace FactoryOrchestrator.Tests.Unit.Webhooks;

/// Routes run commands through the real Cancel/Approve/Reject handlers against in-memory state.
internal sealed class RunCommandMediator(InMemoryRuns runs, InMemoryRunControl control, InMemoryAttention attention) : IMediator
{
    public async ValueTask<TResponse> Send<TResponse>(ICommand<TResponse> command, CancellationToken cancellationToken = default)
    {
        object result = command switch
        {
            CancelRunCommand c => (object)await new CancelRunHandler(
                control, runs, new RecordingFiringStarts(), NullLogger<CancelRunHandler>.Instance).Handle(c, cancellationToken),
            ApproveGateCommand a => await new ApproveGateHandler(control, attention).Handle(a, cancellationToken),
            RejectGateCommand r => await new RejectGateHandler(control, attention).Handle(r, cancellationToken),
            _ => throw new NotSupportedException(command.GetType().Name),
        };
        return (TResponse)result;
    }

    public ValueTask<TResponse> Send<TResponse>(IRequest<TResponse> request, CancellationToken cancellationToken = default) =>
        throw new NotSupportedException();
    public ValueTask<TResponse> Send<TResponse>(IQuery<TResponse> query, CancellationToken cancellationToken = default) =>
        throw new NotSupportedException();
    public ValueTask<object?> Send(object request, CancellationToken cancellationToken = default) =>
        throw new NotSupportedException();
    public IAsyncEnumerable<TResponse> CreateStream<TResponse>(IStreamQuery<TResponse> query, CancellationToken cancellationToken = default) =>
        throw new NotSupportedException();
    public IAsyncEnumerable<TResponse> CreateStream<TResponse>(IStreamRequest<TResponse> request, CancellationToken cancellationToken = default) =>
        throw new NotSupportedException();
    public IAsyncEnumerable<TResponse> CreateStream<TResponse>(IStreamCommand<TResponse> command, CancellationToken cancellationToken = default) =>
        throw new NotSupportedException();
    public IAsyncEnumerable<object?> CreateStream(object request, CancellationToken cancellationToken = default) =>
        throw new NotSupportedException();
    public ValueTask Publish<TNotification>(TNotification notification, CancellationToken cancellationToken = default) where TNotification : INotification =>
        ValueTask.CompletedTask;
    public ValueTask Publish(object notification, CancellationToken cancellationToken = default) =>
        ValueTask.CompletedTask;
}
