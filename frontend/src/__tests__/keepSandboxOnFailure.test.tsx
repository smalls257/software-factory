import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { HowSection } from '../components/shared/goalSubmit/HowSection';
import { buildRunRequest, type RunFormValues } from '../components/shared/goalSubmit/runRequest';
import type { Project } from '../core/executionTypes';

const PROJECT = { id: 'p1', name: 'ops-api' } as Project;
const LABEL = 'Keep the Codespace if the run fails';

function values(overrides: Partial<RunFormValues>): RunFormValues {
  return { repo: 'org/ops-api', loopRef: 'deliver@1', taskText: 'ship it', paramsJson: '', observerMode: false, sandboxMode: 'Codespaces', engine: '', keepSandboxOnFailure: false, ...overrides };
}

function paramsOf(overrides: Partial<RunFormValues>) {
  const request = buildRunRequest(PROJECT, values(overrides), null);
  if (typeof request === 'string') throw new Error(request);
  return request.params;
}

describe('run request keep-sandbox param', () => {
  it('sends true when Codespaces is chosen and the box is checked', () => {
    expect(paramsOf({ keepSandboxOnFailure: true })).toEqual({ keep_sandbox_on_failure: true });
  });

  it('sends nothing, not false, when unchecked', () => {
    expect(paramsOf({ keepSandboxOnFailure: false })).toBeNull();
  });

  it.each(['Docker', 'Local'] as const)('drops a checked box once the mode is %s', (sandboxMode) => {
    expect(paramsOf({ sandboxMode, keepSandboxOnFailure: true })).toBeNull();
  });

  it('keeps the loop params the user typed alongside it', () => {
    expect(paramsOf({ keepSandboxOnFailure: true, paramsJson: '{"depth":2}' })).toEqual({ depth: 2, keep_sandbox_on_failure: true });
  });
});

function renderHow(sandboxMode: 'Docker' | 'Codespaces' | 'Local', keepSandboxOnFailure: boolean, onChange = vi.fn()) {
  const noop = () => undefined;
  render(<HowSection loopRef="" loopOptions={[]} sandboxMode={sandboxMode} engine="" engineOptions={[]} paramsJson=""
    keepSandboxOnFailure={keepSandboxOnFailure} onChangeLoopRef={noop} onChangeSandboxMode={noop} onChangeEngine={noop}
    onChangeParamsJson={noop} onChangeKeepSandboxOnFailure={onChange} />);
  return onChange;
}

describe('keep-sandbox checkbox in the run dialog', () => {
  it('shows with the 24-hour hint for Codespaces and reports toggles', () => {
    const onChange = renderHow('Codespaces', false);
    fireEvent.click(screen.getByRole('checkbox', { name: LABEL }));
    expect(onChange).toHaveBeenCalledWith(true);
    expect(screen.getByText(/deleted automatically after 24 hours/)).toBeTruthy();
  });

  it('reflects a checked value', () => {
    renderHow('Codespaces', true);
    expect((screen.getByRole('checkbox', { name: LABEL }) as HTMLInputElement).checked).toBe(true);
  });

  it.each(['Docker', 'Local'] as const)('is hidden for %s', (mode) => {
    renderHow(mode, true);
    expect(screen.queryByRole('checkbox', { name: LABEL })).toBeNull();
  });
});
