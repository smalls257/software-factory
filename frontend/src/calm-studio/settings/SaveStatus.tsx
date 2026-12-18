import React from 'react';
import type { SaveFlash } from './useSaveFlash';

interface Props { dirty: boolean; flash: SaveFlash }

/** Failure and unsaved states outrank the transient "Saved" so a stale confirmation never hides a problem. */
export const SaveStatus: React.FC<Props> = ({ dirty, flash }) => {
  const view = pickView(dirty, flash);
  return (
    <span role="status" aria-live="polite" className="settings-save-status">
      {view && <span className={`pill ${view.tone}`}>{view.text}</span>}
    </span>
  );
};

function pickView(dirty: boolean, flash: SaveFlash): { text: string; tone: string } | null {
  if (flash === 'saving') return { text: 'Saving…', tone: 'pill--warn' };
  if (flash === 'failed') return { text: 'Save failed', tone: 'pill--danger' };
  if (dirty) return { text: 'Unsaved changes', tone: 'pill--warn' };
  if (flash === 'saved') return { text: 'Saved', tone: 'pill--ok' };
  return null;
}
