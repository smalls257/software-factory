import React, { useEffect } from 'react';
import type { Project } from '../../core/executionTypes';
import type { QualitySnapshot } from '../../core/harnessTypes';
import { useFactory } from '../../state/useFactoryStore';

export interface ProjectQualityCardProps {
  project: Project | null;
}

function selectLatestProjectSnapshot(project: Project, snapshots: QualitySnapshot[]): QualitySnapshot | null {
  const repoSet = new Set(project.repos.map((r) => r.repo));
  const matching = snapshots.filter(
    (s) => s.projectId === project.id || (!s.projectId && repoSet.has(s.repo)),
  );
  return matching[0] ?? snapshots[0] ?? null;
}

export const ProjectQualityCard: React.FC<ProjectQualityCardProps> = ({ project }) => {
  const { state, actions } = useFactory();
  const snapshots = state.harness?.qualitySnapshots ?? [];

  useEffect(() => {
    if (project?.id) {
      void actions.harnessActions?.refreshFleetTelemetry(project.id);
    }
  }, [project?.id]);

  if (!project) return null;

  const latest = selectLatestProjectSnapshot(project, snapshots);

  return (
    <div className="calm-card" style={{ marginBottom: 18 }} aria-label="Project quality snapshot">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, marginBottom: 10 }}>
        <div>
          <strong style={{ fontSize: 14 }}>Codebase Quality Snapshot</strong>
          {latest && (
            <span className="mono" style={{ fontSize: 11.5, color: 'var(--muted)', marginLeft: 8 }}>
              {latest.repo} · {latest.createdAt ? latest.createdAt.slice(0, 19).replace('T', ' ') : 'latest run'}
            </span>
          )}
        </div>
        <button
          type="button"
          className="btn btn-sm"
          disabled={Boolean(state.loading.analytics)}
          onClick={() => void actions.harnessActions?.refreshFleetTelemetry(project.id)}
        >
          Refresh Quality
        </button>
      </div>

      {!latest ? (
        <div style={{ fontSize: 12.5, color: 'var(--muted)' }}>
          No quality snapshots recorded for this project yet.
        </div>
      ) : (
        <table className="table-clean">
          <thead>
            <tr>
              <th>Overall Score (↑)</th>
              <th>Maintainability (↑)</th>
              <th>Max Complexity (↓)</th>
              <th>Violations (↓)</th>
              <th>Files Analyzed</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><span className="pill pill--ok mono">{latest.overallScore}</span></td>
              <td className="mono">{latest.maintainabilityIndex}</td>
              <td className="mono">{latest.maxComplexity}</td>
              <td>
                <span className={`pill mono ${latest.totalViolations > 0 ? 'pill--warn' : 'pill--ok'}`}>
                  {latest.totalViolations}
                </span>
              </td>
              <td className="mono">{latest.filesAnalyzed}</td>
            </tr>
          </tbody>
        </table>
      )}
    </div>
  );
};
