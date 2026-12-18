import React, { useState } from 'react';
import { ChoiceSelect, type ChoiceOption } from './ChoiceSelect';
import { NEWEST, parseRef } from '../../core/newestRefs';

export interface LoopBindingSelectProps {
  /** Accessible name of the control. */
  label: string;
  id?: string;
  /** `name@N` (pinned) or `name@latest` (follows the newest published version). */
  value: string;
  /** Published versions per loop name, newest first. Loops with none are not offered. */
  publishedVersions: Readonly<Record<string, readonly number[]>>;
  onChange: (ref: string) => void;
  disabled?: boolean;
}

/** One dropdown for a saved loop setting: per loop, "always newest" or a pin to its newest version.
 *  "Show all versions" at the bottom of the list adds older versions to pin to. */
export const LoopBindingSelect: React.FC<LoopBindingSelectProps> = ({ label, id, value, publishedVersions, onChange, disabled }) => {
  const [showAll, setShowAll] = useState(false);
  const footer = (
    <label><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} />Show all versions</label>
  );
  return (
    <ChoiceSelect id={id} className="mono" label={label} value={value} disabled={disabled} footer={footer}
      options={loopBindingOptions(publishedVersions, value, showAll)} onChange={onChange} />
  );
};

export function loopBindingOptions(published: Readonly<Record<string, readonly number[]>>, value: string, showAll: boolean): ChoiceOption[] {
  const options = Object.entries(published)
    .filter(([, versions]) => versions.length > 0)
    .flatMap(([name, versions]) => optionsForLoop(name, versions, showAll));
  // A current pin outside the visible list still shows as selected, without widening the list.
  return value && !options.some((o) => o.value === value) ? [...options, { value, label: pinnedLabel(value) }] : options;
}

function optionsForLoop(name: string, versions: readonly number[], showAll: boolean): ChoiceOption[] {
  const [newest, ...older] = versions;
  return [
    { value: `${name}@${NEWEST}`, label: `${name} · always newest (v${newest})`, title: 'Each new run uses the newest published version' },
    { value: `${name}@${newest}`, label: `${name}@${newest}`, title: 'Pinned: keeps this version after newer ones are published' },
    ...(showAll ? older.map((v) => ({ value: `${name}@${v}`, label: `${name}@${v}`, title: 'Pinned to an older version' })) : []),
  ];
}

function pinnedLabel(ref: string): string {
  const { name, version } = parseRef(ref);
  return version === null ? `${name} · always newest` : `${name}@${version}`;
}
