import React, { useEffect, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import type { MemoryRecord } from '../../core/harnessTypes';
import { useFactory } from '../../state/useFactoryStore';
import { MemoryCard } from './MemoryCard';
import { MEMORY_TYPES, PinMemoryForm } from './PinMemoryForm';

const MEMORY_TYPE_FILTER_OPTIONS = [{ value: '', label: 'all' }, ...MEMORY_TYPES.map((t) => ({ value: t, label: t }))];

// A blank query is the service's "browse" mode: it returns the newest memories without ranking.
const RECENT_MEMORY_LIMIT = 20;

export const RegistryMemoriesTab: React.FC = () => {
  const { state, actions } = useFactory();
  const project = state.projects.find((p) => p.id === state.selection.projectId) ?? state.projects[0] ?? null;
  const memories = state.harness?.memories ?? [];
  const busy = Boolean(state.loading.memories);
  const [query, setQuery] = useState('');
  const [typeFilter, setTypeFilter] = useState('');
  const search = () => actions.harnessActions?.searchMemories({ query: query.trim(), memory_type: typeFilter || null, k: RECENT_MEMORY_LIMIT });

  useEffect(() => { void actions.harnessActions?.searchMemories({ query: '', k: RECENT_MEMORY_LIMIT }); }, []);

  return (
    <div className="registry-stack">
      <form className="calm-card registry-search-grid" onSubmit={(e) => { e.preventDefault(); void search(); }}>
        <div>
          <label className="field-label" htmlFor="mem-search-q">Search memories</label>
          <input id="mem-search-q" className="input" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Leave empty to see the most recent memories" />
        </div>
        <div>
          <label className="field-label" htmlFor="mem-search-type">Memory Type</label>
          <ChoiceSelect id="mem-search-type" label="Memory Type" value={typeFilter} options={MEMORY_TYPE_FILTER_OPTIONS} onChange={setTypeFilter} />
        </div>
        <button type="submit" className="btn btn-primary">{query.trim() ? 'Search Memories' : 'Show Recent'}</button>
      </form>
      <PinMemoryForm project={project} busy={busy} onPin={(body) => actions.harnessActions?.createMemory(body)} />
      <MemoryList memories={memories} query={query} busy={busy} />
    </div>
  );
};

const MemoryList: React.FC<{ memories: MemoryRecord[]; query: string; busy: boolean }> = ({ memories, query, busy }) => {
  const { actions } = useFactory();
  if (memories.length === 0) {
    return <div className="calm-card registry-empty-cell">{query.trim() ? 'No memories matched this search.' : 'No memories saved yet. Pin one above.'}</div>;
  }
  return (
    <div className="registry-stack registry-stack--tight">
      {memories.map((m) => (
        <MemoryCard
          key={m.id} record={m} busy={busy}
          onSave={(id, content, confidence) => void actions.harnessActions?.updateMemory(id, { content, confidence, memory_type: m.memory_type })}
          onPrune={(id) => void actions.harnessActions?.deleteMemory(id)}
        />
      ))}
    </div>
  );
};
