import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  buildConditionDict,
  draftToLoopDefinition,
  generatePythonLoopDsl,
  loopVersionToDraft,
  parseEdgeCondition,
  toPythonLiteral,
  type StudioLoopDraft,
} from '../core/loopDslGenerator';
import { buildJqlPreview, createEmptyJiraIntakeFilter } from '../core/studioTypes';
import { STARTER_ACTIONS, STARTER_LOOPS, starterLoopName } from '../core/starterLibrary';

describe('loopDslGenerator & JQL preview', () => {
  it('generates PhaseBuilder-valid Python @loop DSL and LoopDefinition for macro lifecycle loops', () => {
    const macro: StudioLoopDraft = {
      name: starterLoopName(STARTER_LOOPS.deliverFeature),
      version: 1,
      description: 'End-to-end delivery lifecycle',
      executionMode: 'standard',
      maxCycles: 3,
      outputs: ['branch', 'pr_url', 'pr_merged'],
      isMacro: true,
      phases: [
        { id: 'discovery', name: '1. Discovery', type: 'discovery', environment: '', slotName: 'discovery_loop', childLoopRef: STARTER_LOOPS.triageTicket, gateType: 'always_done', onFailure: '' },
        { id: 'deploy', name: '4. Deploy', type: 'deploy', environment: 'production', slotName: 'deploy_loop', childLoopRef: STARTER_LOOPS.runGithubDeploy, gateType: 'deploy_healthy', onFailure: 'discovery' },
      ],
      nodes: [],
      edges: [],
    };

    const py = generatePythonLoopDsl(macro);
    expect(py).toContain('@loop(');
    expect(py).toContain(`name="${starterLoopName(STARTER_LOOPS.deliverFeature)}"`);
    expect(py).toContain('return loop.phases(');
    expect(py).toContain('lifecycles=["${discovery_loop}"]');
    expect(py).toContain('environment="production"');
    expect(py).toContain('gate=phase_gate.deploy_healthy()');
    expect(py).toContain('on_failure="discovery"');
    expect(py).toContain(`slot("deploy_loop", type="lifecycle_ref", default="${STARTER_LOOPS.runGithubDeploy}")`);

    const def = draftToLoopDefinition(macro);
    expect(def.graph?.phases).toHaveLength(2);
    expect(def.graph?.phases?.[1].lifecycles).toEqual([{ ref: '${deploy_loop}' }]);
    expect(Array.isArray(def.params) && def.params).toHaveLength(2);
  });

  it('round-trips observer execution_mode and gated DAG nodes with ${slot} params', () => {
    const dag: StudioLoopDraft = {
      name: starterLoopName(STARTER_LOOPS.watchHealth),
      version: 2,
      description: 'Health observer',
      executionMode: 'observer',
      maxCycles: 1,
      outputs: ['error'],
      isMacro: false,
      phases: [],
      nodes: [
        { id: 'probe', kind: 'action', ref: `${STARTER_ACTIONS.checkHealthUrl}@1`, params: { url: '${prod_health_url}', timeout_seconds: 10 }, x: 60, y: 120 },
        { id: 'alert', kind: 'action', ref: 'ask_for_help@1', params: { severity: 'critical' }, x: 290, y: 120 },
      ],
      edges: [
        { id: 'e-1', source: 'probe', target: 'alert', conditionKind: 'on_error', field: '', value: '' },
      ],
    };

    const py = generatePythonLoopDsl(dag);
    expect(py).toContain('execution_mode="observer"');
    expect(py).toContain(`action("${STARTER_ACTIONS.checkHealthUrl}@1", params={"url": "\${prod_health_url}", "timeout_seconds": 10})`);
    expect(py).toContain('(probe.id, alert.id, when("error", "is_not_null"))');
    expect(py).toContain('(alert.id, "END", when("error", "is_null"))');

    const def = draftToLoopDefinition(dag);
    expect(def.execution_mode).toBe('observer');
    const roundTripped = loopVersionToDraft(
      { id: 'l-1', namespace: 'local', name: starterLoopName(STARTER_LOOPS.watchHealth), description: 'Health observer', is_active: true },
      {
        id: 'lv-1', loop_id: 'l-1', namespace: 'local', name: starterLoopName(STARTER_LOOPS.watchHealth), version: 2,
        graph: def.graph ?? null, params: def.params ?? null, outputs: def.outputs ?? null,
        repeat_config: def.repeat_config ?? null, content_hash: 'abc123',
      },
    );
    expect(roundTripped.executionMode).toBe('observer');
    expect(roundTripped.nodes[0].params.url).toBe('${prod_health_url}');
  });

  it('compiles always edges to { always: true }, emits Python True/False/None literals, and deduplicates shared node baseNames', () => {
    expect(toPythonLiteral({ strict: true, dry_run: false, fallback: null, retries: 3, tags: ['a', 'b'] })).toBe(
      '{"strict": True, "dry_run": False, "fallback": None, "retries": 3, "tags": ["a", "b"]}',
    );

    const cond = buildConditionDict({ id: 'e-always', source: 'step_a', target: 'step_b', conditionKind: 'always', field: '', value: '' });
    expect(cond).toEqual({ always: true });
    expect(parseEdgeCondition(cond)).toEqual({ kind: 'always', field: '', value: '' });

    const draft: StudioLoopDraft = {
      name: 'verify_flow',
      version: 1,
      description: 'Checks Python literal emission and ALWAYS edge',
      executionMode: 'standard',
      maxCycles: 1,
      outputs: ['error'],
      isMacro: false,
      phases: [],
      nodes: [
        { id: 'check', kind: 'action', ref: 'run_suite@1', params: { fail_fast: true, allow_skip: false, seed: null, note: 'line1\n"quoted"' }, x: 60, y: 120 },
        { id: 'notify', kind: 'action', ref: 'emit_report@1', params: {}, x: 290, y: 120 },
      ],
      edges: [
        { id: 'e-0', source: 'check', target: 'notify', conditionKind: 'always', field: '', value: '' },
      ],
    };

    const py = generatePythonLoopDsl(draft);
    expect(py).toContain('"fail_fast": True');
    expect(py).toContain('"allow_skip": False');
    expect(py).toContain('"seed": None');
    expect(py).toContain('"note": "line1\\n\\"quoted\\""');
    expect(py).not.toContain(': true');
    expect(py).not.toContain(': false');
    expect(py).not.toContain(': null');
    expect(py).toContain('(check.id, notify.id, ALWAYS)');

    const def = draftToLoopDefinition(draft);
    const firstEdge = def.graph?.edges?.[0];
    expect(firstEdge && !Array.isArray(firstEdge) ? firstEdge.condition : null).toEqual({ always: true });

    const dupDraft = loopVersionToDraft(null, {
      id: 'lv-dup',
      loop_id: 'l-dup',
      namespace: 'local',
      name: 'dup_nodes',
      version: 1,
      graph: {
        nodes: ['action:run_suite@1', 'action:run_suite@1', { ref: 'action:run_suite@2' }],
        edges: [{ source: 'action:run_suite@1', target: 'END', condition: { always: true } }],
      },
      params: null,
      outputs: ['error'],
      repeat_config: null,
      content_hash: 'dup123',
    });
    expect(dupDraft.nodes.map((n) => n.id)).toEqual(['run_suite', 'run_suite_2', 'run_suite_3']);
  });

  it('builds deterministic escaped JQL preview matching backend JiraIntakeJqlBuilder', () => {
    const jql = buildJqlPreview('PAY', {
      ...createEmptyJiraIntakeFilter(),
      issueTypes: ['Sub-task', 'Bug'],
      statuses: ['Ready for Dev'],
      parentEpic: 'PAY-400',
      includeLabels: ['factory-ready'],
      excludeLabels: ['pci-manual-only'],
    });
    expect(jql).toBe(
      'project = "PAY" AND issuetype in ("Sub-task", "Bug") AND status in ("Ready for Dev") AND parent = "PAY-400" AND labels in ("factory-ready") AND labels not in ("pci-manual-only") ORDER BY created DESC',
    );
  });

  it('enforces zero model-vendor brand literals and zero browser API keys across frontend/src', () => {
    const srcDir = path.resolve(__dirname, '..');
    const bannedCodes = [
      [111, 112, 101, 110, 97, 105], // vendor 1
      [97, 110, 116, 104, 114, 111, 112, 105, 99], // vendor 2
      [99, 108, 97, 117, 100, 101], // family 1
      [103, 112, 116, 45], // family 2 prefix
      [103, 101, 109, 105, 110, 105], // family 3
      [113, 119, 101, 110], // family 4
      [108, 108, 97, 109, 97], // family 5
      [109, 105, 115, 116, 114, 97, 108], // family 6
      [100, 101, 101, 112, 115, 101, 101, 107], // family 7
      [115, 111, 110, 110, 101, 116], // tier 1
    ].map((arr) => String.fromCharCode(...arr));

    const walk = (dir: string): string[] => {
      const out: string[] = [];
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) out.push(...walk(full));
        else if (/\.(ts|tsx|css)$/.test(entry.name)) out.push(full);
      }
      return out;
    };

    for (const file of walk(srcDir)) {
      const content = fs.readFileSync(file, 'utf8');
      const lower = content.toLowerCase();
      for (const term of bannedCodes) {
        expect(lower, `${path.relative(srcDir, file)} matched banned literal`).not.toContain(term);
      }
      expect(content).not.toContain(['ORCHESTRATOR', 'API', 'KEY'].join('_'));
      expect(content).not.toContain(['CONTEXT', 'SERVICE', 'API', 'KEY'].join('_'));
    }
  });
});
