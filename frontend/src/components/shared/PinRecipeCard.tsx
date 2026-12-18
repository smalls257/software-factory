import React from 'react';
import type { PinRecord } from '../../core/catalogTypes';
import { summarizePinDiff } from '../../core/pinDiff';

export interface PinRecipeCardProps {
  pin: PinRecord | null;
  /** The task's loop ref (name@version), used until the pin has loaded. */
  loopRef: string | null;
  comparePin?: PinRecord | null;
  onOpenInStudio: (loopName: string, loopVersion: number | null) => void;
}

interface RecipeIdentity { name: string; version: number | null }

function recipeIdentity(pin: PinRecord | null, loopRef: string | null): RecipeIdentity | null {
  const name = pin?.loop?.name ?? pin?.loop_name ?? loopRef?.split('@')[0];
  if (!name) return null;
  const version = pin?.loop?.version ?? pin?.loop_version ?? Number(loopRef?.split('@')[1]);
  return { name, version: Number.isFinite(version) && version > 0 ? version : null };
}

// The run's recipe is browsed in Studio; the drawer only names it and links there at the pinned version.
export const PinRecipeCard: React.FC<PinRecipeCardProps> = ({ pin, loopRef, comparePin, onOpenInStudio }) => {
  const identity = recipeIdentity(pin, loopRef);
  if (!identity) return <div className="fc-pin-view fc-pin-view--empty">This run has no recorded loop.</div>;
  return (
    <section className="fc-pin-view" aria-label="Loop recipe">
      <div className="fc-pin-view__actions">
        <span>
          <strong>{identity.name}</strong>
          {identity.version !== null && <span className="mono"> v{identity.version}</span>}
          {pin && <span style={{ color: 'var(--muted)', fontSize: 12 }}> · {pin.closure.nodes.length} nodes</span>}
        </span>
        <button type="button" className="btn btn-sm" onClick={() => onOpenInStudio(identity.name, identity.version)}>
          Open in Studio
        </button>
      </div>
      {pin && comparePin && <PinDiffPanel pin={pin} comparePin={comparePin} />}
    </section>
  );
};

const PinDiffPanel: React.FC<{ pin: PinRecord; comparePin: PinRecord }> = ({ pin, comparePin }) => {
  const diff = summarizePinDiff(pin, comparePin);
  return (
    <div className="fc-pin-view__diff" aria-label="Pin diff summary">
      <div><strong>Recipe changed:</strong> {diff.hashChanged ? `Yes (${comparePin.content_hash.slice(0, 8)} → ${pin.content_hash.slice(0, 8)})` : 'No, identical'}</div>
      <div><strong>Params changed:</strong> {diff.changedParams.join(', ') || 'none'}</div>
      <div><strong>Node versions changed:</strong> {diff.changedNodes.join(', ') || 'none'}</div>
    </div>
  );
};
