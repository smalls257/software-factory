import React, { useState } from 'react';

type CopyState = 'idle' | 'copied' | 'failed';

const BUTTON_LABEL: Readonly<Record<CopyState, string>> = { idle: 'Copy', copied: 'Copied', failed: 'Copy failed' };

/**
 * Ids are identifiers, not destinations: shown as plain muted text (no link styling)
 * with an explicit copy button. A failed copy says so instead of pretending it worked.
 */
export const CopyableId: React.FC<{ label: string; value: string; shown?: string }> = ({ label, value, shown }) => {
  const [state, setState] = useState<CopyState>('idle');
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setState('copied');
    } catch (error) {
      console.warn(`Could not copy ${label}`, error);
      setState('failed');
    }
  };
  return (
    <span className="copy-id">
      <span>{label}</span>
      <span className="mono copy-id__value" title={value}>{shown ?? value}</span>
      <button type="button" className="btn btn-sm copy-id__btn" aria-label={`Copy ${label}`} onClick={() => void copy()}>
        {BUTTON_LABEL[state]}
      </button>
    </span>
  );
};
