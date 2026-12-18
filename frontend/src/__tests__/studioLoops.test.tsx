import fs from 'node:fs';
import path from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LoopsStudioTab } from '../calm-studio/studio/LoopsStudioTab';
import { DagLoopCanvas } from '../calm-studio/studio/DagLoopCanvas';
import { MacroLifecycleView } from '../calm-studio/studio/MacroLifecycleView';
import { contextApi } from '../api/contextApi';
import type { Loop } from '../core/catalogTypes';
import { draftToLoopDefinition, type StudioLoopDraft } from '../core/loopDslGenerator';
import { STARTER_LOOPS, starterLoopName } from '../core/starterLibrary';
import { createInitialFactoryState } from '../state/storeReducer';
import type { FactoryActions, FactoryContextValue, FactoryState } from '../state/storeTypes';
import { chooseOption } from './chooseOption';

const mockUseFactory = vi.fn<() => FactoryContextValue>();
vi.mock('../state/useFactoryStore', () => ({ useFactory: () => mockUseFactory() }));

const REPO_ROOT = path.resolve(__dirname, '..', '..', '..');
const GOLDEN = path.join(REPO_ROOT, 'scripts', 'gates', 'wire', 'studio_loop_definition.golden.json');

const loopRow = (name: string, latest: number | null): Loop => ({
  id: `l-${name}`, namespace: 'local', name, description: '', is_active: true, latest_version: latest,
});

function customDraft(patch: Partial<StudioLoopDraft> = {}): StudioLoopDraft {
  return {
    name: 'my_loop', version: 3, description: 'd', executionMode: 'standard', maxCycles: 1, outputs: ['error'],
    isMacro: false, phases: [], edges: [],
    nodes: [{ id: 'coder', kind: 'agent', ref: 'coder@2', params: {}, x: 0, y: 0 }],
    ...patch,
  };
}

function makeContext(draft: StudioLoopDraft, loops: Loop[] = [loopRow('my_loop', 3)]): FactoryContextValue {
  const state: FactoryState = { ...createInitialFactoryState('studio'), loops };
  state.studioSurface = { ...state.studioSurface!, loopDraft: draft, loopDraftDirty: false };
  const actions = {
    updateSelection: vi.fn(),
    refreshLoopDetail: vi.fn().mockResolvedValue(undefined),
    publishLoop: vi.fn().mockResolvedValue({ name: draft.name, version: 4 }),
    harnessActions: {
      validatePinDryRun: vi.fn().mockResolvedValue(null),
      validateLoopDefinition: vi.fn().mockResolvedValue({ ok: true, content_hash: 'ab'.repeat(32), node_count: 1 }),
    },
    studioActions: {
      setStudioSurface: vi.fn((patch) => { state.studioSurface = { ...state.studioSurface!, ...patch }; }),
      openArtifactPrModal: vi.fn(),
    },
  } as unknown as FactoryActions;
  return { state, actions };
}

describe('Studio loop validation', () => {
  beforeEach(() => vi.restoreAllMocks());

  it('Validate sends the draft body the user sees, not a published ref', async () => {
    const draft = customDraft({ version: 3 });
    const ctx = makeContext(draft);
    mockUseFactory.mockReturnValue(ctx);
    render(<LoopsStudioTab />);
    fireEvent.click(screen.getByRole('button', { name: /Validate/ }));
    await waitFor(() => expect(ctx.actions.harnessActions!.validateLoopDefinition).toHaveBeenCalled());
    expect(ctx.actions.harnessActions!.validateLoopDefinition).toHaveBeenCalledWith(draftToLoopDefinition(draft));
    expect(ctx.actions.harnessActions!.validatePinDryRun).not.toHaveBeenCalled();
  });

  it('clears the green banner as soon as the draft changes', async () => {
    mockUseFactory.mockReturnValue(makeContext(customDraft()));
    render(<LoopsStudioTab />);
    fireEvent.click(screen.getByRole('button', { name: /Validate/ }));
    expect(await screen.findByText(/Validated/)).toBeInTheDocument();
    chooseOption('Loop execution mode', 'Observe only');
    expect(screen.queryByText(/Validated/)).not.toBeInTheDocument();
  });

  it('shows the server detail when validation fails', async () => {
    const ctx = makeContext(customDraft());
    vi.mocked(ctx.actions.harnessActions!.validateLoopDefinition).mockResolvedValue({ ok: false, error: 'node x unreachable' });
    mockUseFactory.mockReturnValue(ctx);
    render(<LoopsStudioTab />);
    fireEvent.click(screen.getByRole('button', { name: /Validate/ }));
    expect(await screen.findByText(/node x unreachable/)).toBeInTheDocument();
  });

  it('posts the definition to /loops/validate', async () => {
    const spy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ content_hash: 'h', node_count: 1 }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
    const def = draftToLoopDefinition(customDraft());
    await contextApi.validateLoopDefinition(def);
    expect(spy.mock.calls[0][0]).toBe('/context-api/loops/validate');
    expect(JSON.parse((spy.mock.calls[0][1] as RequestInit).body as string)).toEqual(def);
  });
});

describe('Studio loop publish paths', () => {
  beforeEach(() => vi.restoreAllMocks());

  it('Publish + Open Git PR publishes first, then opens loops/<name>.json holding the LoopDefinition', async () => {
    const draft = customDraft();
    const ctx = makeContext(draft);
    mockUseFactory.mockReturnValue(ctx);
    render(<LoopsStudioTab />);
    fireEvent.click(screen.getByRole('button', { name: 'Publish + Open Git PR' }));
    await waitFor(() => expect(ctx.actions.studioActions!.openArtifactPrModal).toHaveBeenCalled());
    expect(ctx.actions.publishLoop).toHaveBeenCalledWith(draftToLoopDefinition(draft));
    const modal = vi.mocked(ctx.actions.studioActions!.openArtifactPrModal).mock.calls[0][0]!;
    expect(modal.path).toBe('loops/my_loop.json');
    expect(JSON.parse(modal.content)).toEqual(JSON.parse(JSON.stringify(draftToLoopDefinition(draft))));
  });

  it('says which version publishing will create', () => {
    mockUseFactory.mockReturnValue(makeContext(customDraft()));
    render(<LoopsStudioTab />);
    expect(screen.getByText(/^Publishing creates v\d+$/)).toBeInTheDocument();
  });

  it('does not open a PR when the publish failed', async () => {
    const ctx = makeContext(customDraft());
    vi.mocked(ctx.actions.publishLoop).mockResolvedValue(null);
    mockUseFactory.mockReturnValue(ctx);
    render(<LoopsStudioTab />);
    fireEvent.click(screen.getByRole('button', { name: 'Publish + Open Git PR' }));
    await waitFor(() => expect(ctx.actions.publishLoop).toHaveBeenCalled());
    expect(ctx.actions.studioActions!.openArtifactPrModal).not.toHaveBeenCalled();
  });

  it('refuses to publish a synthesized fallback graph under an existing loop name', async () => {
    const ctx = makeContext(customDraft({ synthesized: true, nodes: [] }));
    mockUseFactory.mockReturnValue(ctx);
    render(<LoopsStudioTab />);
    fireEvent.click(screen.getByRole('button', { name: 'Publish to Registry' }));
    expect(await screen.findByText(/synthesized/i)).toBeInTheDocument();
    expect(ctx.actions.publishLoop).not.toHaveBeenCalled();
  });
});

describe('Studio loop pickers use latest_version', () => {
  const noop = vi.fn();
  it('DagLoopCanvas offers @3 for a loop at v3 and disables an unpublished loop', () => {
    render(
      <DagLoopCanvas draft={customDraft({ name: 'other' })} loops={[loopRow('child', 3), loopRow('fresh', null)]} agents={[]} catalogNodes={[]}
        selectedNodeId={null} selectedEdgeId={null} onSelectNode={noop} onSelectEdge={noop} onUpdateDraft={noop} inspector={null} />,
    );
    expect(screen.getByRole('button', { name: /\+ child@3/ })).toBeEnabled();
    expect(screen.queryByText(/child@1/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /fresh/ })).toBeDisabled();
  });

  it('MacroLifecycleView lists @3 for a loop at v3 and disables an unpublished loop', () => {
    const draft = customDraft({ isMacro: true, nodes: [], phases: [] });
    render(<MacroLifecycleView draft={draft} availableLoops={[loopRow('child', 3), loopRow('fresh', null)]} onUpdateDraft={noop} onDrillIntoChild={noop} />);
    expect(screen.getByRole('button', { name: /child@3/ })).toBeEnabled();
    expect(screen.getByRole('button', { name: /fresh/ })).toBeDisabled();
  });
});

describe('Studio serializer output', () => {
  const canvasDraft = customDraft({
    name: 'studio-golden', version: 1,
    nodes: [
      { id: 'coder', kind: 'agent', ref: 'coder@1', params: { stack: 'go' }, x: 0, y: 0 },
      { id: 'reviewer', kind: 'agent', ref: 'reviewer@1', params: {}, x: 0, y: 0 },
    ],
    edges: [{ id: 'e-1', source: 'coder', target: 'reviewer', conditionKind: 'on_success', field: '', value: '' }],
  });

  it('routes the error of every node that has a success edge', () => {
    const edges = draftToLoopDefinition(canvasDraft).graph!.edges as Array<{ source: string; target: string; condition: Record<string, unknown> }>;
    const fromCoder = edges.filter((e) => e.source === 'agent:coder@1');
    expect(fromCoder.some((e) => e.condition.op === 'is_not_null')).toBe(true);
    const fromReviewer = edges.filter((e) => e.source === 'agent:reviewer@1');
    expect(fromReviewer).toEqual([{ source: 'agent:reviewer@1', target: 'END', condition: { always: true } }]);
  });

  it('matches the golden definition that the context-service gates test reads', () => {
    const produced = `${JSON.stringify(draftToLoopDefinition(canvasDraft), null, 2)}\n`;
    if (process.env.WRITE_GOLDEN) fs.writeFileSync(GOLDEN, produced);
    expect(fs.readFileSync(GOLDEN, 'utf8')).toBe(produced);
  });
});

describe('starter library versions', () => {
  it('match the loops under starter-kit/loops', () => {
    for (const ref of Object.values(STARTER_LOOPS)) {
      const file = path.join(REPO_ROOT, 'starter-kit', 'loops', `${starterLoopName(ref)}.json`);
      expect(JSON.parse(fs.readFileSync(file, 'utf8')).version).toBe(Number(ref.split('@')[1]));
    }
  });
});
