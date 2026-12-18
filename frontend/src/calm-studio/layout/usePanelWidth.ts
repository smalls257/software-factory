import { useCallback, useState } from 'react';
import { readStoredFlag, readStoredNumber, writeStored } from './panelStorage';

export interface PanelWidthSpec {
  /** localStorage key; null keeps the width in memory only. */
  storageKey: string | null;
  defaultWidth: number;
  min: number;
  max: number;
}

export function clampWidth(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, Math.round(value)));
}

export function usePanelWidth(spec: PanelWidthSpec) {
  const { storageKey, defaultWidth, min, max } = spec;
  const [width, setWidth] = useState(() =>
    clampWidth(readStoredNumber(storageKey, defaultWidth), min, max));

  const resize = useCallback((next: number) => {
    const clamped = clampWidth(next, min, max);
    setWidth(clamped);
    writeStored(storageKey, clamped);
  }, [storageKey, min, max]);

  const reset = useCallback(() => resize(defaultWidth), [resize, defaultWidth]);
  return { width, resize, reset };
}

export function usePersistedFlag(storageKey: string, initial = false) {
  const [value, setValue] = useState(() => readStoredFlag(storageKey, initial));
  const toggle = useCallback(() => {
    setValue((prev) => {
      writeStored(storageKey, !prev);
      return !prev;
    });
  }, [storageKey]);
  return { value, toggle };
}
