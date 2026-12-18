import React, { useEffect, useMemo, useState } from 'react';
import { applyMarks, findMatches, stepIndex } from '../../core/searchMarks';
import { viewLinesToText, type ViewLine } from '../../core/viewLines';
import { LineList } from './LineList';

export interface ContentViewerProps {
  title: string;
  lines: ViewLine[];
  onClose: () => void;
}

function useEscapeToClose(onClose: () => void) {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => { if (event.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
}

function useCopyFeedback(text: string) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };
  return { copied, copy };
}

/** Near-full-viewport reader for long logs and JSON: search, copy, Esc to close. */
export const ContentViewer: React.FC<ContentViewerProps> = ({ title, lines, onClose }) => {
  const [query, setQuery] = useState('');
  const [current, setCurrent] = useState(0);
  const matches = useMemo(() => findMatches(lines, query), [lines, query]);
  const shown = useMemo(() => applyMarks(lines, matches, current), [lines, matches, current]);
  const { copied, copy } = useCopyFeedback(viewLinesToText(lines));
  const go = (direction: 1 | -1) => setCurrent((c) => stepIndex(c, matches.length, direction));
  const onSearchKey = (e: React.KeyboardEvent) => { if (e.key === 'Enter') go(e.shiftKey ? -1 : 1); };
  useEscapeToClose(onClose);

  return (
    <div className="cv-backdrop" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="cv-modal" role="dialog" aria-modal="true" aria-label={title}>
        <div className="cv-head">
          <strong className="cv-title">{title}</strong>
          <input
            className="input cv-search" aria-label="Search content" placeholder="Search (Enter = next)…" autoFocus
            value={query} onChange={(e) => { setQuery(e.target.value); setCurrent(0); }} onKeyDown={onSearchKey}
          />
          <span className="mono cv-count" aria-live="polite">
            {query.trim() ? `${matches.length ? current + 1 : 0} / ${matches.length} matches` : `${lines.length} lines`}
          </span>
          <button type="button" className="btn btn-sm" aria-label="Previous match" disabled={!matches.length} onClick={() => go(-1)}>↑</button>
          <button type="button" className="btn btn-sm" aria-label="Next match" disabled={!matches.length} onClick={() => go(1)}>↓</button>
          <button type="button" className="btn btn-sm" onClick={() => void copy()}>{copied ? 'Copied' : 'Copy'}</button>
          <button type="button" className="btn btn-sm" aria-label="Close viewer" onClick={onClose}>Close (Esc)</button>
        </div>
        <div className="cv-body"><LineList lines={shown} /></div>
      </div>
    </div>
  );
};
