import React, { useEffect, useState } from 'react';
import type { MemoryRecord } from '../../core/harnessTypes';

export const MemoryCard: React.FC<{
  record: MemoryRecord;
  busy: boolean;
  onSave: (id: string, content: string, confidence: number) => void;
  onPrune: (id: string) => void;
}> = ({ record, busy, onSave, onPrune }) => {
  const [content, setContent] = useState(record.content);
  const [confidence, setConfidence] = useState(String(record.confidence ?? 0.85));

  useEffect(() => {
    setContent(record.content);
    setConfidence(String(record.confidence ?? 0.85));
  }, [record.id, record.content, record.confidence]);

  const parsedConf = Math.min(1, Math.max(0, Number(confidence) || 0));

  return (
    <div className="calm-card" style={{ padding: '12px 14px' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 8 }}>
        <div style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}>
          <span className="pill pill--accent mono">{record.memory_type}</span>
          <span className="pill mono">{record.scope}</span>
          <span className="pill mono">score {(record.score ?? 0).toFixed(2)}</span>
        </div>
        <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
          <label className="mono" style={{ fontSize: 11.5, color: 'var(--muted)' }}>
            conf{' '}
            <input
              type="number"
              min={0}
              max={1}
              step={0.05}
              aria-label={`Confidence for memory ${record.id}`}
              className="input mono"
              style={{ width: 68, display: 'inline-block', padding: '3px 6px' }}
              value={confidence}
              onChange={(e) => setConfidence(e.target.value)}
            />
          </label>
          <button type="button" className="btn btn-sm" disabled={busy || !content.trim()} onClick={() => onSave(record.id, content.trim(), parsedConf)}>
            Save
          </button>
          <button type="button" className="btn btn-danger btn-sm" disabled={busy} onClick={() => onPrune(record.id)}>
            Prune
          </button>
        </div>
      </div>
      <textarea
        className="textarea"
        aria-label={`Content for memory ${record.id}`}
        rows={2}
        value={content}
        onChange={(e) => setContent(e.target.value)}
      />
    </div>
  );
};
