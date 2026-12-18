import { useCallback, useEffect, useRef, useState } from 'react';

export type SaveFlash = 'idle' | 'saving' | 'saved' | 'failed';

const SAVED_VISIBLE_MS = 3000;

/** Tracks one card's save so the user sees a confirmation (or a failure) next to the button they pressed. */
export function useSaveFlash() {
  const [flash, setFlash] = useState<SaveFlash>('idle');
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  const run = useCallback(async (save: () => Promise<boolean | void | undefined>) => {
    if (timer.current) clearTimeout(timer.current);
    setFlash('saving');
    try {
      const ok = await save();
      setFlash(ok === false ? 'failed' : 'saved');
    } catch (err) {
      setFlash('failed');
      throw err;
    }
    timer.current = setTimeout(() => setFlash('idle'), SAVED_VISIBLE_MS);
  }, []);

  return { flash, run };
}
