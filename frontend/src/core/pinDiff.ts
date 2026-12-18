import type { PinRecord } from './catalogTypes';

export interface PinDiffSummary {
  hashChanged: boolean;
  changedParams: string[];
  changedNodes: string[];
}

// What differs between two runs' frozen recipes: the closure hash, bound params and node versions.
export function summarizePinDiff(current: PinRecord, other: PinRecord): PinDiffSummary {
  return {
    hashChanged: current.content_hash !== other.content_hash,
    changedParams: changedParamKeys(current.bound_params ?? {}, other.bound_params ?? {}),
    changedNodes: changedNodeVersions(nodeVersions(current), nodeVersions(other)),
  };
}

function changedParamKeys(current: Record<string, unknown>, other: Record<string, unknown>): string[] {
  const keys = Array.from(new Set([...Object.keys(current), ...Object.keys(other)]));
  return keys.filter((key) => JSON.stringify(current[key]) !== JSON.stringify(other[key]));
}

function nodeVersions(pin: PinRecord): Map<string, number> {
  return new Map((pin.closure?.nodes ?? []).map((n) => [n.name, n.version]));
}

function changedNodeVersions(current: Map<string, number>, other: Map<string, number>): string[] {
  const names = Array.from(new Set([...current.keys(), ...other.keys()]));
  return names.flatMap((name) => {
    const now = current.get(name);
    const before = other.get(name);
    if (now === undefined) return [`-${name}@${before}`];
    if (before === undefined) return [`+${name}@${now}`];
    return now === before ? [] : [`${name}: @${before}→@${now}`];
  });
}
