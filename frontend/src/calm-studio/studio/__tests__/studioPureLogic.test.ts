import { describe, expect, it } from 'vitest';
import type { StudioDagEdgeDraft, StudioDagNodeDraft } from '../../../core/loopDslGenerator';
import { edgesToDraw, failureTargetsBySource, shortConditionLabel, toReactFlowEdges, type DagEdgeData } from '../dagEdges';
import { failureHandlerIds, findLoopBackEdges, layoutLoopGraph } from '../../../core/loopGraphLayout';
import { groupByName } from '../versionGroups';

const node = (id: string): StudioDagNodeDraft => ({ id, kind: 'action', ref: `${id}@1`, params: {}, x: 0, y: 0 });
const edge = (id: string, source: string, target: string, conditionKind: StudioDagEdgeDraft['conditionKind'] = 'on_success'): StudioDagEdgeDraft =>
  ({ id, source, target, conditionKind, field: 'verdict', value: 'ok' });

describe('groupByName', () => {
  it('collapses versions into one newest-first group per name', () => {
    const groups = groupByName([{ name: 'coder', version: 1 }, { name: 'coder', version: 4 }, { name: 'gate', version: 2 }]);
    expect(groups.map((g) => g.name)).toEqual(['coder', 'gate']);
    expect(groups[0].versions.map((v) => v.version)).toEqual([4, 1]);
  });
});

describe('layoutLoopGraph', () => {
  it('places each step below its predecessor, in flow order rather than definition order', () => {
    const laid = layoutLoopGraph([node('c'), node('a'), node('b')], [edge('1', 'a', 'b'), edge('2', 'b', 'c')]);
    const y = new Map(laid.map((n) => [n.id, n.y]));
    expect(y.get('a')!).toBeLessThan(y.get('b')!);
    expect(y.get('b')!).toBeLessThan(y.get('c')!);
  });

  it('keeps the entry on top when a rework edge loops back, whatever order the steps are defined in', () => {
    const steps = [node('rework'), node('check'), node('code'), node('start')];
    const flow = [edge('1', 'start', 'code'), edge('2', 'code', 'check'), edge('3', 'check', 'rework', 'field_eq'), edge('4', 'rework', 'code')];
    expect(findLoopBackEdges(steps, flow)).toEqual(new Set(['4']));
    const y = new Map(layoutLoopGraph(steps, flow).map((n) => [n.id, n.y]));
    expect(y.get('start')!).toBeLessThan(y.get('code')!);
    expect(y.get('code')!).toBeLessThan(y.get('check')!);
    expect(y.get('check')!).toBeLessThan(y.get('rework')!);
  });

  it('puts steps reached only by failure routes in a row below the main flow', () => {
    const steps = [node('fail'), node('a'), node('b')];
    const flow = [edge('1', 'a', 'b'), edge('2', 'a', 'fail', 'on_error'), edge('3', 'b', 'fail', 'on_error')];
    expect(failureHandlerIds(steps, flow)).toEqual(new Set(['fail']));
    const y = new Map(layoutLoopGraph(steps, flow).map((n) => [n.id, n.y]));
    expect(y.get('fail')!).toBeGreaterThan(y.get('b')!);
  });

  it('lays out a loop with a retry cycle and keeps the entry first', () => {
    const laid = layoutLoopGraph([node('a'), node('b')], [edge('1', 'a', 'b'), edge('2', 'b', 'a', 'field_eq')]);
    expect(laid[0].y).toBeLessThan(laid[1].y);
  });
});

describe('shortConditionLabel', () => {
  it('shows the value, or the flag name for true/false', () => {
    expect(shortConditionLabel('field_eq', 'check_outcome', 'passed')).toBe('passed');
    expect(shortConditionLabel('field_neq', 'risk_class', 'fast_track')).toBe('not fast_track');
    expect(shortConditionLabel('field_eq', 'gate_passed', 'true')).toBe('gate_passed');
    expect(shortConditionLabel('field_neq', 'review_passed', 'true')).toBe('not review_passed');
    expect(shortConditionLabel('field_eq', 'approved', 'false')).toBe('not approved');
  });
});

describe('failure routes', () => {
  const edges = [edge('1', 'a', 'b'), edge('2', 'a', 'fail', 'on_error'), edge('3', 'b', 'fail', 'on_error')];

  it('lists each step\'s failure targets for its card', () => {
    expect(failureTargetsBySource(edges).get('a')).toEqual(['fail']);
    expect(failureTargetsBySource(edges).get('b')).toEqual(['fail']);
  });

  it('draws failure lines only when asked', () => {
    expect(edgesToDraw(edges, false).map((e) => e.id)).toEqual(['1']);
    expect(edgesToDraw(edges, true)).toHaveLength(3);
  });
});

describe('toReactFlowEdges', () => {
  it('uses plain labels and keeps the raw condition', () => {
    const edges = toReactFlowEdges([edge('1', 'a', 'b'), edge('2', 'a', 'c', 'on_error'), edge('3', 'a', 'd', 'field_eq')], null);
    const data = edges.map((e) => e.data as DagEdgeData);
    expect(data.map((d) => d.text)).toEqual(['', 'on error', 'ok']);
    expect(data.map((d) => d.tone)).toEqual(['success', 'error', 'conditional']);
    expect(data.map((d) => d.showLabel)).toEqual([false, true, true]);
  });

  it('draws one chip per step, joining distinct conditions with "or" and naming each sender on hover', () => {
    const fanIn = [edge('1', 'py', 'commit', 'field_eq'), edge('2', 'ts', 'commit', 'field_eq'), edge('3', 'verdict', 'rework', 'field_eq'),
      { ...edge('4', 'check', 'rework', 'field_eq'), value: 'failed' }, edge('5', 'a', 'commit')];
    const data = toReactFlowEdges(fanIn, null).map((e) => e.data as DagEdgeData);
    expect(data.map((d) => d.showLabel)).toEqual([true, false, true, false, false]);
    expect(data[0].text).toBe('ok');
    expect(data[2].text).toBe('ok or failed');
    expect(data[2].rawLabel).toBe('verdict: verdict == ok\ncheck: verdict == failed');
  });

});
