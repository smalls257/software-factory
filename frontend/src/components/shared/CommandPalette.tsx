import React, { useEffect, useMemo, useState } from 'react';
import { Search, X } from 'lucide-react';
import type { CommandPaletteItem } from '../../core/shellTypes';
import { buildPaletteItems, matchesPaletteQuery, paletteKindLabel } from './paletteItems';
import './commandPalette.css';
import { useFactory } from '../../state/useFactoryStore';

export const CommandPalette: React.FC = () => {
  const { state, actions } = useFactory();
  const [query, setQuery] = useState('');
  const [cursor, setCursor] = useState(0);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && (e.key.toLowerCase() === 'k' || e.key.toLowerCase() === 'p')) {
        e.preventDefault();
        actions.setCommandPaletteOpen(!state.commandPaletteOpen);
      } else if (e.key === 'Escape' && state.commandPaletteOpen) {
        actions.setCommandPaletteOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [state.commandPaletteOpen, actions]);

  const filtered = useMemo(() => {
    const items = buildPaletteItems(state);
    return items.filter((item) => matchesPaletteQuery(item, query)).slice(0, 20);
  }, [state, query]);

  useEffect(() => {
    if (cursor >= filtered.length) setCursor(Math.max(0, filtered.length - 1));
  }, [filtered.length, cursor]);

  if (!state.commandPaletteOpen) return null;

  const activate = (item: CommandPaletteItem) => {
    if (item.shellTarget) actions.switchShell(item.shellTarget);
    if (item.selectionPatch) actions.updateSelection(item.selectionPatch);
    actions.setCommandPaletteOpen(false);
    setQuery('');
  };

  return (
    <div className="fc-palette-backdrop" role="dialog" aria-modal="true" aria-label="Command palette">
      <div className="fc-palette">
        <div className="fc-palette__input-row">
          <Search size={15} aria-hidden="true" />
          <input
            autoFocus
            value={query}
            placeholder="Jump to Sessions, Studio, Project Intake, Org Registry, or Settings…"
            onChange={(e) => { setQuery(e.target.value); setCursor(0); }}
            onKeyDown={(e) => {
              if (e.key === 'ArrowDown') { e.preventDefault(); setCursor((c) => Math.min(c + 1, Math.max(0, filtered.length - 1))); }
              if (e.key === 'ArrowUp') { e.preventDefault(); setCursor((c) => Math.max(c - 1, 0)); }
              if (e.key === 'Enter' && filtered[cursor]) { e.preventDefault(); activate(filtered[cursor]); }
            }}
          />
          <button type="button" className="fc-icon-btn" aria-label="Close palette" onClick={() => actions.setCommandPaletteOpen(false)}>
            <X size={14} />
          </button>
        </div>
        <ul className="fc-palette__list">
          {filtered.map((item, idx) => (
            <li key={item.id}>
              <button
                type="button"
                className={`fc-palette__item${idx === cursor ? ' is-selected' : ''}`}
                onClick={() => activate(item)}
              >
                <span className="fc-palette__kind">{paletteKindLabel(item.kind)}</span>
                <span className="fc-palette__title" title={item.title}>{item.title}</span>
                <span className="fc-palette__sub">{item.subtitle}</span>
              </button>
            </li>
          ))}
          {filtered.length === 0 && <li className="fc-palette__empty">No matching entities</li>}
        </ul>
      </div>
    </div>
  );
};
