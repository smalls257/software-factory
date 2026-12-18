// Violation prevented: Black Box. The control plane never holds secret values, so the only way an
// operator can see why a run will fail pre-flight is the names each worker reports.
export interface SecretDeclaration { kind: string; id: string; env_key?: string | null }
export interface SecretRequirement { name: string; declared_by: SecretDeclaration[] }
export interface WorkerReadiness {
  workerId: string; secretNames: string[]; githubMode: string; reportedAt: string; stale: boolean;
}
export interface SecretReadinessSurface { requirements: SecretRequirement[]; workers: WorkerReadiness[] }

export type CellState = 'present' | 'missing' | 'stale';
export interface ReadinessCell { workerId: string; state: CellState }
export interface ReadinessRow { name: string; declaredBy: string[]; cells: ReadinessCell[] }

// Workers report every 60 s, so three minutes of silence means the report no longer describes the worker.
export const STALE_AFTER_MS = 3 * 60_000;

export function readinessMatrix(requirements: SecretRequirement[], workers: WorkerReadiness[], now: number): ReadinessRow[] {
  return requirements.map((req) => ({
    name: req.name,
    declaredBy: req.declared_by.map(describeDeclaration),
    cells: workers.map((w) => ({ workerId: w.workerId, state: cellState(req.name, w, now) })),
  }));
}

function cellState(name: string, worker: WorkerReadiness, now: number): CellState {
  // A stale report cannot prove presence or absence, so it never reads as either.
  if (worker.stale || now - Date.parse(worker.reportedAt) > STALE_AFTER_MS) return 'stale';
  return worker.secretNames.includes(name) ? 'present' : 'missing';
}

function describeDeclaration(d: SecretDeclaration): string {
  return d.env_key ? `${d.kind} ${d.id} (${d.env_key})` : `${d.kind} ${d.id}`;
}
