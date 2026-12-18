import React, { useId, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';

export interface ChoiceOption { value: string; label: string; /** Hover hint, e.g. the raw value behind a friendly label. */ title?: string }

export interface ChoiceSelectProps {
  /** Accessible name; also names the list. */
  label: string;
  value: string;
  options: readonly ChoiceOption[];
  onChange: (value: string) => void;
  /** Lets an existing <label htmlFor> point at the control. */
  id?: string;
  disabled?: boolean;
  /** Extra classes on the button, e.g. a compact size. */
  className?: string;
  title?: string;
  /** Drawn under the options inside the open list, e.g. a "show all versions" checkbox. */
  footer?: React.ReactNode;
}

// The list opens leftward when the control sits near the window's right edge, so it stays on screen.
const LIST_MIN_WIDTH_PX = 200;

/** A fixed-choice dropdown drawn inside the page. A native select element hands its popup to the operating
 *  system, which on macOS placed it outside the browser window for controls near the right edge;
 *  drawing the list in the page keeps it on screen and styled like the rest of the app. */
export const ChoiceSelect: React.FC<ChoiceSelectProps> = ({ label, value, options, onChange, id, disabled, className, title, footer }) => {
  const listId = useId();
  const buttonRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [alignRight, setAlignRight] = useState(false);
  const current = options.find((o) => o.value === value);

  const openList = () => {
    const rect = buttonRef.current?.getBoundingClientRect();
    setAlignRight(Boolean(rect && rect.left + LIST_MIN_WIDTH_PX > window.innerWidth));
    setActive(Math.max(options.findIndex((o) => o.value === value), 0));
    setOpen(true);
  };
  const pick = (option: ChoiceOption) => { onChange(option.value); setOpen(false); buttonRef.current?.focus(); };
  const onKeyDown = (e: React.KeyboardEvent) => {
    const step = keyStep(e.key);
    if (step !== 0) { e.preventDefault(); if (!open) openList(); else setActive((i) => clampIndex(i + step, options.length)); return; }
    if ((e.key === 'Enter' || e.key === ' ') && open && options[active]) { e.preventDefault(); pick(options[active]); }
  };

  return (
    <div className="choice-select" onKeyDown={(e) => { if (e.key === 'Escape' && open) { e.stopPropagation(); setOpen(false); buttonRef.current?.focus(); } }} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOpen(false); }}>
      <button
        ref={buttonRef} id={id} type="button" className={`select choice-select__button${className ? ` ${className}` : ''}`}
        aria-label={label} disabled={disabled} title={title}
        aria-haspopup="listbox" aria-expanded={open} aria-controls={listId}
        onClick={() => (open ? setOpen(false) : openList())} onKeyDown={onKeyDown}
      >
        <span>{current?.label ?? value}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>
      {open && (
        <ChoiceList id={listId} label={label} options={options} value={value} active={active} alignRight={alignRight} onPick={pick} onHover={setActive} footer={footer} />
      )}
    </div>
  );
};

const ChoiceList: React.FC<{
  id: string; label: string; options: readonly ChoiceOption[]; value: string; active: number; alignRight: boolean;
  onPick: (option: ChoiceOption) => void; onHover: (index: number) => void; footer?: React.ReactNode;
}> = ({ id, label, options, value, active, alignRight, onPick, onHover, footer }) => (
  <div className={`choice-select__list${alignRight ? ' choice-select__list--right' : ''}`}>
    <ul id={id} role="listbox" aria-label={label} className="choice-select__options">
      {options.map((o, i) => (
        <li
          key={o.value} role="option" aria-selected={o.value === value} title={o.title}
          className={`choice-select__option${i === active ? ' choice-select__option--active' : ''}`}
          onMouseDown={(e) => { e.preventDefault(); onPick(o); }} onMouseEnter={() => onHover(i)}
        >{o.label}</li>
      ))}
    </ul>
    {footer && <div className="choice-select__footer">{footer}</div>}
  </div>
);

function keyStep(key: string): number {
  if (key === 'ArrowDown') return 1;
  return key === 'ArrowUp' ? -1 : 0;
}

function clampIndex(index: number, length: number): number {
  return Math.min(Math.max(index, 0), Math.max(length - 1, 0));
}
