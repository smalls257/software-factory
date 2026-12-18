import { beforeEach, describe, expect, it } from 'vitest';
import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { PanelResizeHandle } from '../calm-studio/layout/PanelResizeHandle';
import { clampWidth, usePanelWidth, usePersistedFlag } from '../calm-studio/layout/usePanelWidth';

const SPEC = { storageKey: 'test.panel', defaultWidth: 300, min: 200, max: 500 };

beforeEach(() => window.localStorage.clear());

describe('usePanelWidth', () => {
  it('starts at the default and clamps resizes to min and max', () => {
    const { result } = renderHook(() => usePanelWidth(SPEC));
    expect(result.current.width).toBe(300);
    act(() => result.current.resize(9999));
    expect(result.current.width).toBe(500);
    act(() => result.current.resize(10));
    expect(result.current.width).toBe(200);
  });

  it('persists per key and restores on remount, clamped to the current bounds', () => {
    const first = renderHook(() => usePanelWidth(SPEC));
    act(() => first.result.current.resize(420));
    first.unmount();
    expect(renderHook(() => usePanelWidth(SPEC)).result.current.width).toBe(420);
    window.localStorage.setItem('test.panel', '99999');
    expect(renderHook(() => usePanelWidth(SPEC)).result.current.width).toBe(500);
    expect(clampWidth(250.6, 200, 500)).toBe(251);
  });

  it('reset returns to the default width', () => {
    const { result } = renderHook(() => usePanelWidth(SPEC));
    act(() => result.current.resize(450));
    act(() => result.current.reset());
    expect(result.current.width).toBe(300);
  });
});

describe('usePersistedFlag', () => {
  it('toggles and persists', () => {
    const { result } = renderHook(() => usePersistedFlag('test.flag'));
    expect(result.current.value).toBe(false);
    act(() => result.current.toggle());
    expect(result.current.value).toBe(true);
    expect(window.localStorage.getItem('test.flag')).toBe('true');
    expect(renderHook(() => usePersistedFlag('test.flag')).result.current.value).toBe(true);
  });
});

// jsdom's PointerEvent drops clientX, so use a MouseEvent carrying the pointer event type.
function firePointer(el: HTMLElement, type: string, clientX: number) {
  fireEvent(el, new MouseEvent(type, { bubbles: true, clientX }));
}

describe('PanelResizeHandle', () => {
  function Harness({ growsToward }: { growsToward: 'right' | 'left' }) {
    const panel = usePanelWidth(SPEC);
    return (
      <PanelResizeHandle
        label="Resize test" width={panel.width} min={200} max={500}
        growsToward={growsToward} onResize={panel.resize} onReset={panel.reset}
      />
    );
  }

  it('resizes with arrow keys in the panel growth direction and exposes aria values', () => {
    render(<Harness growsToward="right" />);
    const handle = screen.getByRole('separator', { name: 'Resize test' });
    fireEvent.keyDown(handle, { key: 'ArrowRight' });
    expect(handle).toHaveAttribute('aria-valuenow', '316');
    fireEvent.keyDown(handle, { key: 'ArrowLeft', shiftKey: true });
    expect(handle).toHaveAttribute('aria-valuenow', '252');
    fireEvent.keyDown(handle, { key: 'End' });
    expect(handle).toHaveAttribute('aria-valuenow', '500');
    fireEvent.keyDown(handle, { key: 'Home' });
    expect(handle).toHaveAttribute('aria-valuenow', '200');
  });

  it('inverts arrows for a panel that grows leftward and resets on double click', () => {
    render(<Harness growsToward="left" />);
    const handle = screen.getByRole('separator');
    fireEvent.keyDown(handle, { key: 'ArrowLeft' });
    expect(handle).toHaveAttribute('aria-valuenow', '316');
    fireEvent.doubleClick(handle);
    expect(handle).toHaveAttribute('aria-valuenow', '300');
  });

  it('drags with pointer events', () => {
    render(<Harness growsToward="right" />);
    const handle = screen.getByRole('separator');
    firePointer(handle, 'pointerdown', 100);
    firePointer(handle, 'pointermove', 150);
    expect(handle).toHaveAttribute('aria-valuenow', '350');
    firePointer(handle, 'pointerup', 150);
    firePointer(handle, 'pointermove', 400);
    expect(handle).toHaveAttribute('aria-valuenow', '350');
  });
});
