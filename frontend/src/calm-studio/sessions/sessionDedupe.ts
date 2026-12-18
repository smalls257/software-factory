import type { SessionGroupId, SessionRowItem } from './sessionClassifier';

/**
 * A run needing a human decision must not also be counted as failed or finished:
 * the same work would show up twice and overstate the queue. Lower rank wins.
 */
const GROUP_RANK: Readonly<Record<SessionGroupId, number>> = {
  attention: 0, failed: 1, active: 2, observer: 3, completed: 4,
};

function bestRowIndexByRun(rows: SessionRowItem[]): Map<string, number> {
  const best = new Map<string, number>();
  rows.forEach((row, index) => {
    if (!row.runId) return;
    const held = best.get(row.runId);
    if (held === undefined || GROUP_RANK[row.group] < GROUP_RANK[rows[held].group]) best.set(row.runId, index);
  });
  return best;
}

/** Keeps each run in its highest-priority group; ties keep the earlier row. Rows without a run are untouched. */
export function keepEachRunOnce(rows: SessionRowItem[]): SessionRowItem[] {
  const best = bestRowIndexByRun(rows);
  return rows.filter((row, index) => !row.runId || best.get(row.runId) === index);
}
