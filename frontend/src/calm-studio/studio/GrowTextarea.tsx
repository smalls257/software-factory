import React, { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { prettyJson } from '../../core/jsonFormat';
import { jsonToViewLines, type ViewLine } from '../../core/viewLines';
import { ContentViewer } from '../../components/shared/ContentViewer';

export interface GrowTextareaProps {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  minRows?: number;
  placeholder?: string;
  hint?: string;
  /** JSON content is shown pretty and colored in the pop-out viewer. */
  json?: boolean;
}

function plainLines(text: string): ViewLine[] {
  return text.split('\n').map((line, i) => ({ id: `t${i}`, tone: 'plain', text: line, segments: [{ text: line, kind: 'text' }] }));
}

function toViewLines(text: string, json: boolean): ViewLine[] {
  return json && prettyJson(text) !== null ? jsonToViewLines(JSON.parse(text)) : plainLines(text);
}

function useAutoGrow(value: string) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight + 2}px`;
  }, [value]);
  return ref;
}

/** Monospace editor that grows to fit its content so authors can see what they are editing. */
export const GrowTextarea: React.FC<GrowTextareaProps> = ({ id, label, value, onChange, minRows = 12, placeholder, hint, json = false }) => {
  const ref = useAutoGrow(value);
  const [poppedOut, setPoppedOut] = useState(false);
  const lines = useMemo(() => (poppedOut ? toViewLines(value, json) : []), [poppedOut, value, json]);
  return (
    <div className="field-group">
      <div className="grow-head">
        <label className="field-label" htmlFor={id}>{label}</label>
        <button type="button" className="btn btn-sm" aria-label={`Pop out ${label}`} onClick={() => setPoppedOut(true)}>Pop out ⤢</button>
      </div>
      <textarea
        ref={ref} id={id} className="textarea mono grow-textarea" rows={minRows} value={value} placeholder={placeholder}
        onChange={(e) => onChange(e.target.value)}
      />
      {hint && <div className="field-hint">{hint}</div>}
      {poppedOut && <ContentViewer title={label} lines={lines} onClose={() => setPoppedOut(false)} />}
    </div>
  );
};
