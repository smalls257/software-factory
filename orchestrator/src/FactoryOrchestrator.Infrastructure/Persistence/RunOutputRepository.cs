namespace FactoryOrchestrator.Infrastructure.Persistence;

using FactoryOrchestrator.Core.Interfaces;
using FactoryOrchestrator.Core.Models;
using Npgsql;
using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;

public class RunOutputRepository(NpgsqlDataSource dataSource) : IRunOutputRepository
{
    public async Task AppendAsync(Guid runId, IEnumerable<RunOutputChunk> chunks, CancellationToken ct = default)
    {
        var chunkList = chunks.ToList();
        if (!chunkList.Any()) return;

        await using var conn = dataSource.CreateConnection();
        await conn.OpenAsync(ct);
        await using var tx = await conn.BeginTransactionAsync(ct);

        foreach (var chunk in chunkList)
        {
            await using var cmd = conn.CreateCommand();
            cmd.Transaction = tx;
            cmd.CommandText = @"
                INSERT INTO run_output_chunks (run_id, seq, stream, content, node, cycle_number)
                VALUES (@run_id, @seq, @stream, @content, @node, @cycle_number)";

            cmd.Parameters.AddWithValue("run_id", runId);
            cmd.Parameters.AddWithValue("seq", chunk.Seq);
            cmd.Parameters.AddWithValue("stream", chunk.Stream);
            cmd.Parameters.AddWithValue("content", chunk.Content);
            cmd.Parameters.AddWithValue("node", chunk.Node);
            cmd.Parameters.AddWithValue("cycle_number", (object?)chunk.CycleNumber ?? DBNull.Value);

            await cmd.ExecuteNonQueryAsync(ct);
        }

        await tx.CommitAsync(ct);
    }

    public async Task<(IEnumerable<RunOutputChunk> Chunks, long LastSeq)> GetAfterAsync(Guid runId, long afterSeq, int limit = 500, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.OpenAsync(ct);
        await using var cmd = conn.CreateCommand();
        // Use `id` (BIGSERIAL) for ordering — the Python-side `seq` resets to 1
        // for each activity, so sorting by it clusters all phase markers before
        // the bulk coder output. `id` reflects true global insertion order.
        cmd.CommandText = @"
            SELECT id, stream, content, node, cycle_number
            FROM run_output_chunks
            WHERE run_id = @run_id AND id > @after
            ORDER BY id ASC
            LIMIT @limit";

        cmd.Parameters.AddWithValue("run_id", runId);
        cmd.Parameters.AddWithValue("after", afterSeq);
        cmd.Parameters.AddWithValue("limit", limit);

        var chunks = new List<RunOutputChunk>();
        long lastSeq = afterSeq;

        await using var reader = await cmd.ExecuteReaderAsync(ct);
        while (await reader.ReadAsync(ct))
        {
            var id = reader.GetInt64(0);
            var chunk = new RunOutputChunk
            {
                Seq = id,
                Stream = reader.GetString(1),
                Content = reader.GetString(2),
                Node = reader.GetString(3),
                CycleNumber = reader.IsDBNull(4) ? null : reader.GetInt32(4),
            };
            chunks.Add(chunk);
            lastSeq = id;
        }

        return (chunks, lastSeq);
    }

    public async Task<long> CountAsync(Guid runId, CancellationToken ct = default)
    {
        await using var conn = dataSource.CreateConnection();
        await conn.OpenAsync(ct);
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = "SELECT COUNT(*) FROM run_output_chunks WHERE run_id = @run_id";
        cmd.Parameters.AddWithValue("run_id", runId);
        return Convert.ToInt64(await cmd.ExecuteScalarAsync(ct));
    }
}
