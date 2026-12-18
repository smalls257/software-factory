import React, { useState } from 'react';

export interface ChipListInputProps {
  id: string;
  label: string;
  values: string[];
  suggestions?: string[];
  onChange: (values: string[]) => void;
}

/** Typed-and-committed list entry: Enter or comma commits a chip, so authors never hand-edit comma-separated text. */
export const ChipListInput: React.FC<ChipListInputProps> = ({ id, label, values, suggestions = [], onChange }) => {
  const [pending, setPending] = useState('');
  const commit = () => {
    const token = pending.trim();
    if (token && !values.includes(token)) onChange([...values, token]);
    setPending('');
  };
  const onKey = (e: React.KeyboardEvent) => {
    if (e.key !== 'Enter' && e.key !== ',') return;
    e.preventDefault();
    commit();
  };
  return (
    <div className="field-group">
      <label className="field-label" htmlFor={id}>{label}</label>
      <div className="chip-list-box">
        {values.map((v) => (
          <span key={v} className="chip-toggle on chip-list-chip mono">
            {v}
            <button type="button" className="chip-list-remove" aria-label={`Remove ${v}`} onClick={() => onChange(values.filter((x) => x !== v))}>×</button>
          </span>
        ))}
        <input id={id} list={`${id}-options`} className="chip-list-input mono" value={pending} placeholder="Type and press Enter"
          onChange={(e) => setPending(e.target.value)} onKeyDown={onKey} onBlur={commit} />
        <datalist id={`${id}-options`}>{suggestions.map((s) => <option key={s} value={s} />)}</datalist>
      </div>
    </div>
  );
};
