import React, { useState } from 'react';
import type { ProjectRepo } from '../../core/executionTypes';

interface Props {
  repo: ProjectRepo; isActive: boolean;
  onSelect: () => void; onEditGuardrails: () => void; onDetach: () => void;
}

/** Detaching changes what sessions can touch, so it takes a second, explicit click. */
export const RepoChip: React.FC<Props> = ({ repo, isActive, onSelect, onEditGuardrails, onDetach }) => {
  const [confirming, setConfirming] = useState(false);
  return (
    <div className={`intake-repo-chip${isActive ? ' is-active' : ''}`}>
      <button type="button" className="crumb-link mono" aria-label={`Select active repo ${repo.repo}`} onClick={onSelect}>
        {isActive ? '● ' : ''}{repo.repo}
      </button>
      {repo.techStack && <span className="pill">{repo.techStack}</span>}
      <button type="button" className="btn btn-sm mono" aria-label={`Edit AGENTS.md guardrails for ${repo.repo}`} onClick={onEditGuardrails}>AGENTS.md</button>
      {confirming ? (
        <span className="intake-confirm" role="group" aria-label={`Confirm detach ${repo.repo}`}>
          <span>Detach {repo.repo}?</span>
          <button type="button" className="btn btn-danger btn-sm" onClick={onDetach}>Yes, detach</button>
          <button type="button" className="btn btn-sm" onClick={() => setConfirming(false)}>Keep</button>
        </span>
      ) : (
        <button type="button" className="btn btn-danger btn-sm" aria-label={`Detach repo ${repo.repo}`} onClick={() => setConfirming(true)}>Detach</button>
      )}
    </div>
  );
};
