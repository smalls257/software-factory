import React, { useEffect, useRef, useState } from 'react';
import { RuntimeSwitch } from './RuntimeSwitch';
import { Terminal as XTerm } from '@xterm/xterm';
import { FitAddon } from '@xterm/addon-fit';
import { RefreshCw } from 'lucide-react';
import type { TerminalRuntimeMode } from '../../core/harnessTypes';
import { createTerminalNoiseFilter } from '../../core/terminalNoise';
import { StatusBadge } from './StatusBadge';

export interface TerminalPaneProps {
  projectId: string | null;
  role?: string;
  runtimeMode?: TerminalRuntimeMode;
  onRuntimeModeChange?: (mode: TerminalRuntimeMode) => void;
}

export function buildPtyResizeFrame(cols: number, rows: number): Uint8Array {
  return new Uint8Array([0x00, cols & 0xff, (cols >> 8) & 0xff, rows & 0xff, (rows >> 8) & 0xff]);
}

export function sendPtyResize(socket: WebSocket, cols: number, rows: number): void {
  if (socket.readyState === WebSocket.OPEN && cols > 0 && rows > 0) {
    socket.send(buildPtyResizeFrame(cols, rows));
  }
}

export function buildTerminalWsUrl(
  loc: { protocol: string; host: string },
  projectId: string,
  role: string,
  cols: number,
  rows: number,
  runtime: TerminalRuntimeMode = 'container',
): string {
  const proto = loc.protocol === 'https:' ? 'wss:' : 'ws:';
  const pid = encodeURIComponent(projectId);
  return `${proto}//${loc.host}/api/projects/${pid}/terminal?role=${encodeURIComponent(role)}&cols=${cols}&rows=${rows}&runtime=${encodeURIComponent(runtime)}`;
}

export const TerminalPane: React.FC<TerminalPaneProps> = ({
  projectId, role = 'helper', runtimeMode = 'container', onRuntimeModeChange,
}) => {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [wsState, setWsState] = useState<'disconnected' | 'connecting' | 'connected' | 'error'>('disconnected');
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [reconnectSeq, setReconnectSeq] = useState(0);
  const [hiddenLines, setHiddenLines] = useState<string[]>([]);
  const [activeRuntime, setActiveRuntime] = useState<TerminalRuntimeMode>(runtimeMode);

  useEffect(() => { setActiveRuntime(runtimeMode); }, [runtimeMode]);

  const handleSelectRuntime = (next: TerminalRuntimeMode) => {
    setActiveRuntime(next);
    onRuntimeModeChange?.(next);
  };

  useEffect(() => {
    const el = hostRef.current;
    if (!el || !projectId) {
      setWsState('disconnected');
      return;
    }

    const term = new XTerm({ convertEol: true, cursorBlink: true, fontSize: 12 });
    const fitAddon = new FitAddon();
    term.loadAddon(fitAddon);
    term.open(el);
    fitAddon.fit();

    const wsUrl = buildTerminalWsUrl(window.location, projectId, role, term.cols, term.rows, activeRuntime);
    setWsState('connecting');
    setErrorMsg(null);
    setHiddenLines([]);
    const socket = new WebSocket(wsUrl);
    socket.binaryType = 'arraybuffer';

    socket.onopen = () => {
      setWsState('connected');
      sendPtyResize(socket, term.cols, term.rows);
      term.focus();
    };
    const noiseFilter = createTerminalNoiseFilter();
    const decoder = new TextDecoder();
    const showOutput = (text: string) => {
      const { visible, hidden } = noiseFilter.push(text);
      if (visible) term.write(visible);
      if (hidden.length) setHiddenLines((prev) => [...prev, ...hidden]);
    };
    socket.onmessage = (event) => {
      if (typeof event.data === 'string') showOutput(event.data);
      else if (event.data instanceof ArrayBuffer) showOutput(decoder.decode(event.data, { stream: true }));
    };
    socket.onerror = () => {
      setWsState('error');
      setErrorMsg(`WebSocket error on /api/projects/${projectId}/terminal`);
    };
    socket.onclose = (event) => {
      if (event.code !== 1000) {
        setWsState('error');
        setErrorMsg(`Terminal closed (${event.code}${event.reason ? `: ${event.reason}` : ''})`);
      } else {
        setWsState('disconnected');
      }
    };

    const dataDisp = term.onData((data) => {
      if (socket.readyState === WebSocket.OPEN) socket.send(data);
    });
    const observer = typeof ResizeObserver !== 'undefined'
      ? new ResizeObserver(() => { fitAddon.fit(); sendPtyResize(socket, term.cols, term.rows); })
      : null;
    observer?.observe(el);

    return () => {
      observer?.disconnect();
      dataDisp.dispose();
      socket.close(1000);
      term.dispose();
    };
  }, [projectId, role, activeRuntime, reconnectSeq]);

  return (
    <div className="fc-terminal">
      <div className="fc-terminal__bar">
        <span>Terminal ({role})</span>
        <div className="fc-terminal__controls">
          <RuntimeSwitch label="Terminal runtime" mode={activeRuntime} onChange={handleSelectRuntime} />
          <StatusBadge status={wsState} />
          <button type="button" className="fc-btn fc-btn--sm" onClick={() => setReconnectSeq((n) => n + 1)} disabled={!projectId}>
            <RefreshCw size={12} /> Reconnect
          </button>
        </div>
      </div>
      {errorMsg && <div className="fc-terminal__error">{errorMsg}</div>}
      {hiddenLines.length > 0 && (
        <details className="fc-terminal__details">
          <summary>Startup details ({hiddenLines.length} internal lines hidden)</summary>
          <pre>{hiddenLines.join('\n')}</pre>
        </details>
      )}
      {!projectId ? <div className="fc-terminal__empty">Select a project to open an interactive terminal session.</div> : <div ref={hostRef} className="fc-terminal__canvas" />}
    </div>
  );
};
