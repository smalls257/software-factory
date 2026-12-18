import React, { useEffect, useRef, useState } from 'react';
import { ChoiceSelect, type ChoiceOption } from '../../components/shared/ChoiceSelect';
import { useFactory } from '../../state/useFactoryStore';
import { HistoryPager } from './HistoryPager';

const STATUS_OPTIONS = ['', 'Completed', 'Failed', 'Running', 'WaitingGate', 'Cancelled'] as const;
const LIMIT_OPTIONS = [50, 100, 200] as const;
const SEARCH_DEBOUNCE_MS = 300;

interface HistoryFilters { search: string; status: string; loopRef: string; limit: number }

function filtersKey(projectId: string | null, f: HistoryFilters): string {
  return JSON.stringify([projectId, f.search.trim(), f.status, f.loopRef, f.limit]);
}

function useLiveHistoryQuery(filters: HistoryFilters) {
  const { state, actions } = useFactory();
  const projectId = state.selection.projectId;
  const run = (page: number) => void actions.harnessActions?.queryRunsHistory?.({
    projectId: projectId ?? undefined, search: filters.search.trim() || undefined,
    status: filters.status || undefined, loopRef: filters.loopRef || undefined, page, limit: filters.limit,
  });
  // The untouched all-projects view is already loaded; only a real change needs a request.
  const lastKey = useRef<string | null>(projectId ? null : filtersKey(null, filters));
  useEffect(() => {
    const key = filtersKey(projectId, filters);
    if (key === lastKey.current) return;
    lastKey.current = key;
    const timer = setTimeout(() => run(1), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [projectId, filters.search, filters.status, filters.loopRef, filters.limit]);
  return run;
}

const STATUS_CHOICES = STATUS_OPTIONS.map((opt) => ({ value: opt, label: opt ? `Status: ${opt}` : 'Status: All' }));
const LIMIT_CHOICES = LIMIT_OPTIONS.map((size) => ({ value: String(size), label: `${size} / page` }));

const FilterSelect: React.FC<{ label: string; value: string | number; options: ChoiceOption[]; onChange: (v: string) => void }> = (
  { label, value, options, onChange },
) => (
  <ChoiceSelect className="choice-select__button--compact" label={label} value={String(value)} options={options} onChange={onChange} />
);

function loopChoices(loops: Array<{ name: string }>): ChoiceOption[] {
  return [{ value: '', label: 'Loop: All' }, ...loops.map((loop) => ({ value: loop.name, label: loop.name }))];
}

export const SessionHistoryControls: React.FC = () => {
  const { state } = useFactory();
  const [filters, setFilters] = useState<HistoryFilters>({
    search: state.runsQuery?.search ?? '', status: state.runsQuery?.status ?? '',
    loopRef: state.runsQuery?.loopRef ?? '', limit: state.runsQuery?.limit ?? 50,
  });
  const goToPage = useLiveHistoryQuery(filters);
  const set = (patch: Partial<HistoryFilters>) => setFilters((prev) => ({ ...prev, ...patch }));
  const total = state.runsTotal ?? state.runs.length;
  const shown = state.runs.length;
  return (
    <div className="calm-card history-controls" aria-label="Historical run browser">
      {shown < total && <span className="history-count">Showing <strong>{shown}</strong> of <strong>{total}</strong> runs</span>}
      <div className="history-filters">
        <input className="inline-search" type="search" aria-label="Search historical runs" style={{ width: 190 }}
          value={filters.search} placeholder="Search all historical runs…" onChange={(e) => set({ search: e.target.value })} />
        <FilterSelect label="Historical status filter" value={filters.status} options={STATUS_CHOICES} onChange={(status) => set({ status })} />
        <FilterSelect label="Historical loop filter" value={filters.loopRef} options={loopChoices(state.loops)} onChange={(loopRef) => set({ loopRef })} />
        <FilterSelect label="Historical page limit" value={filters.limit} options={LIMIT_CHOICES} onChange={(limit) => set({ limit: Number(limit) })} />
        <HistoryPager view={{ page: state.runsPage ?? 1, limit: filters.limit, total, shown }} onGoTo={goToPage} />
      </div>
    </div>
  );
};
