import React from 'react';

export interface PagerView { page: number; limit: number; total: number; shown: number }

export function pageCount({ limit, total }: Pick<PagerView, 'limit' | 'total'>): number {
  return Math.max(1, Math.ceil(total / limit));
}

/** With a single page, Prev/Next/"p.1" are dead controls, so they are not rendered at all. */
export const HistoryPager: React.FC<{ view: PagerView; onGoTo: (page: number) => void }> = ({ view, onGoTo }) => {
  const pages = pageCount(view);
  if (pages <= 1 && view.page <= 1) return null;
  return (
    <>
      <button type="button" className="btn btn-sm" disabled={view.page <= 1} onClick={() => onGoTo(view.page - 1)}>Prev</button>
      <span className="mono" style={{ fontSize: 11.5, color: 'var(--muted)' }}>page {view.page} of {pages}</span>
      <button type="button" className="btn btn-sm" disabled={view.page >= pages} onClick={() => onGoTo(view.page + 1)}>Next</button>
    </>
  );
};
