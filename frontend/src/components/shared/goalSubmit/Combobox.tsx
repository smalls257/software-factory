import React, { useId, useState } from 'react';

export interface ComboboxOption { value: string; label: string; }

interface ComboboxProps {
  label: string;
  value: string;
  options: ComboboxOption[];
  placeholder?: string;
  hint?: string;
  onChange: (text: string) => void;
  onPick?: (option: ComboboxOption) => void;
}

// Replaces <input list>/<datalist>, which renders the browser's own autocomplete popup and
// cannot be styled or filtered consistently with the rest of the dialog.
export function filterOptions(options: ComboboxOption[], query: string, narrow: boolean): ComboboxOption[] {
  const needle = query.trim().toLowerCase();
  if (!narrow || !needle) return options;
  return options.filter((o) => o.label.toLowerCase().includes(needle));
}

export const Combobox: React.FC<ComboboxProps> = ({ label, value, options, placeholder, hint, onChange, onPick }) => {
  const baseId = useId();
  const [open, setOpen] = useState(false);
  const [narrow, setNarrow] = useState(false);
  const [active, setActive] = useState(0);
  const visible = filterOptions(options, value, narrow);
  const listId = `${baseId}-list`;

  const pick = (option: ComboboxOption) => {
    onChange(option.value);
    onPick?.(option);
    setOpen(false);
    setNarrow(false);
  };

  const moveActive = (step: number) => {
    setOpen(true);
    setActive((i) => Math.min(Math.max(i + step, 0), Math.max(visible.length - 1, 0)));
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') { e.preventDefault(); moveActive(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); moveActive(-1); }
    else if (e.key === 'Enter' && open && visible[active]) { e.preventDefault(); pick(visible[active]); }
    else if (e.key === 'Escape' && open) { e.stopPropagation(); setOpen(false); }
  };

  return (
    <div className="fc-field fc-combo">
      <label htmlFor={`${baseId}-input`}>{label}</label>
      <input
        id={`${baseId}-input`} role="combobox" aria-expanded={open} aria-controls={listId}
        aria-autocomplete="list" aria-activedescendant={open && visible[active] ? `${baseId}-opt-${active}` : undefined}
        autoComplete="off" spellCheck={false} value={value} placeholder={placeholder}
        onChange={(e) => { onChange(e.target.value); setNarrow(true); setActive(0); setOpen(true); }}
        onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onKeyDown={onKeyDown}
      />
      {open && visible.length > 0 && (
        <ul id={listId} role="listbox" aria-label={label} className="fc-combo__list">
          {visible.map((o, i) => (
            <li
              key={o.value} id={`${baseId}-opt-${i}`} role="option" aria-selected={i === active}
              className={i === active ? 'fc-combo__option fc-combo__option--active' : 'fc-combo__option'}
              onMouseDown={(e) => { e.preventDefault(); pick(o); }} onMouseEnter={() => setActive(i)}
            >{o.label}</li>
          ))}
        </ul>
      )}
      {hint && <small className="fc-field__hint">{hint}</small>}
    </div>
  );
};
