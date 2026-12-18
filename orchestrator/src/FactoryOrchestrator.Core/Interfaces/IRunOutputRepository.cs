namespace FactoryOrchestrator.Core.Interfaces;

using FactoryOrchestrator.Core.Models;
using System;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;

public interface IRunOutputRepository
{
    Task AppendAsync(Guid runId, IEnumerable<RunOutputChunk> chunks, CancellationToken ct = default);
    Task<(IEnumerable<RunOutputChunk> Chunks, long LastSeq)> GetAfterAsync(Guid runId, long afterSeq, int limit = 500, CancellationToken ct = default);
    Task<long> CountAsync(Guid runId, CancellationToken ct = default);
}
