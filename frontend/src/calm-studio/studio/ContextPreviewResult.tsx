import React, { useEffect, useRef } from 'react';
import type { CompiledContextPreview } from '../../core/harnessTypes';
import type { ApiErrorPayload } from '../../core/platformTypes';

export interface ContextPreviewResultProps {
  compiling: boolean;
  error: ApiErrorPayload | string | null;
  preview: CompiledContextPreview | null;
}

/** Without this panel a compile that is slow, fails, or matches nothing looks identical to a dead button. */
export const ContextPreviewResult: React.FC<ContextPreviewResultProps> = ({ compiling, error, preview }) => {
  const anchor = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (preview || error) anchor.current?.scrollIntoView?.({ block: 'nearest' });
  }, [preview, error]);

  return (
    <div ref={anchor} aria-live="polite">
      {compiling && <div className="preview-status" role="status">Compiling context… waiting on /context-api/context/compile</div>}
      {error && <ErrorStatus error={error} />}
      {preview && !compiling && <PreviewBody preview={preview} />}
    </div>
  );
};

const ErrorStatus: React.FC<{ error: ApiErrorPayload | string }> = ({ error }) => (
  <div className="preview-status preview-status--error" role="alert">
    <strong>Context compile failed.</strong>{' '}
    {typeof error === 'string' ? error : `${error.status === 0 ? 'Network error' : `HTTP ${error.status}`} on ${error.endpoint}: ${error.detail}`}
  </div>
);

const PreviewBody: React.FC<{ preview: CompiledContextPreview }> = ({ preview }) => {
  const { metadata, compiled_payload: payload } = preview;
  return (
    <section aria-label="Compiled context result">
      <div className="calm-card" style={{ padding: '9px 12px', marginBottom: 12, fontSize: 12 }}>
        <div><strong>Tokens:</strong> <span className="mono">{metadata.tokens_used} / {metadata.tokens_budget}</span></div>
        <div><strong>Memories:</strong> <span className="mono">{metadata.memories_included} included · {metadata.memories_excluded} excluded</span></div>
        <div><strong>Compile Time (↓):</strong> <span className="mono">{metadata.compilation_time_ms} ms</span></div>
      </div>
      {payload.memories.length === 0 && (
        <div className="preview-status">No memories matched within the token budget.</div>
      )}
      <div className="field-label">Compiled payload (JSON)</div>
      <pre className="preview-json" aria-label="Compiled context JSON">{JSON.stringify(payload, null, 2)}</pre>
    </section>
  );
};
