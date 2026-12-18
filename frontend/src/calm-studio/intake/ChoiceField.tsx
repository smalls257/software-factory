import React from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';

interface Props {
  id: string; label: string; value: string; placeholder?: string;
  choices?: readonly string[]; emptyLabel?: string; onChange: (next: string) => void;
}

/** A dropdown when the app knows the valid values; a text box only when it genuinely does not. */
export const ChoiceField: React.FC<Props> = ({ id, label, value, placeholder, choices, emptyLabel = 'Any', onChange }) => (
  <div className="field-group">
    <label className="field-label" htmlFor={id}>{label}</label>
    {choices && choices.length > 0 ? (
      <ChoiceSelect
        id={id} className="mono" label={label} value={value} onChange={onChange}
        options={[{ value: '', label: emptyLabel }, ...choices.map((c) => ({ value: c, label: c }))]}
      />
    ) : (
      <input id={id} className="input mono" value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
    )}
  </div>
);
