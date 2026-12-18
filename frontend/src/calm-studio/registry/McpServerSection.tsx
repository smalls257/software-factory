import React, { useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import type { McpServerCreateBody, McpServerUpdateBody } from '../../api/contextPlatformApi';
import { useFactory } from '../../state/useFactoryStore';
import type { McpServer } from '../../core/catalogTypes';
import {
  buildMcpCreateBody, buildMcpUpdateBody, emptyMcpFormValues, mcpFormProblems, mcpFormValuesFromServer, type McpFormValues,
} from './mcpFormModel';

const TRANSPORT_OPTIONS = ['streamable_http', 'sse', 'stdio'].map((transport) => ({ value: transport, label: transport }));

interface McpFormProps {
  idPrefix: string; initial: McpFormValues; editing: boolean; submitLabel: string;
  onSubmit: (values: McpFormValues) => Promise<boolean>; onCancel?: () => void;
}

const McpServerForm: React.FC<McpFormProps> = ({ idPrefix, initial, editing, submitLabel, onSubmit, onCancel }) => {
  const [values, setValues] = useState(initial);
  const set = (patch: Partial<McpFormValues>) => setValues((v) => ({ ...v, ...patch }));
  const [problems, setProblems] = useState<string[]>([]);
  const stdio = values.transport === 'stdio';
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!values.name.trim() || !values.endpoint.trim()) return;
    const found = mcpFormProblems(values);
    setProblems(found);
    if (found.length > 0) return;
    if (await onSubmit(values) && !editing) setValues(emptyMcpFormValues());
  };
  return (
    <form className="calm-card registry-mcp-form" onSubmit={(e) => void submit(e)}>
      <div><label className="field-label" htmlFor={`${idPrefix}-name`}>MCP Server Name</label><input id={`${idPrefix}-name`} className="input mono" value={values.name} disabled={editing} onChange={(e) => set({ name: e.target.value })} placeholder="docs-search" required /></div>
      <div><label className="field-label" htmlFor={`${idPrefix}-tr`}>Transport</label><InfoTip about="Transport" text="How the factory connects to the server. streamable_http and sse reach it at a URL; stdio starts it as a local command." /><ChoiceSelect id={`${idPrefix}-tr`} label="Transport" value={values.transport} disabled={editing} options={TRANSPORT_OPTIONS} onChange={(value) => set({ transport: value as McpFormValues['transport'] })} /></div>
      <div><label className="field-label" htmlFor={`${idPrefix}-ep`}>{stdio ? 'Command' : 'URL Endpoint'}</label><input id={`${idPrefix}-ep`} className="input mono" value={values.endpoint} onChange={(e) => set({ endpoint: e.target.value })} placeholder={stdio ? 'npx -y some-server --flag' : 'https://mcp.internal/tools'} required /></div>
      <div><label className="field-label" htmlFor={`${idPrefix}-desc`}>Description</label><input id={`${idPrefix}-desc`} className="input" value={values.description} onChange={(e) => set({ description: e.target.value })} /></div>
      <div><label className="field-label" htmlFor={`${idPrefix}-env`}>Environment (KEY=value per line)</label><textarea id={`${idPrefix}-env`} className="input mono" rows={3} value={values.envText} onChange={(e) => set({ envText: e.target.value })} /></div>
      <div><label className="field-label" htmlFor={`${idPrefix}-hdr`}>Headers (Name: value per line)</label><textarea id={`${idPrefix}-hdr`} className="input mono" rows={3} value={values.headersText} onChange={(e) => set({ headersText: e.target.value })} /></div>
      {problems.length > 0 && <div role="alert" className="pill pill--warn">{problems.join('; ')}</div>}
      <div className="registry-mcp-form__actions">
        <button type="submit" className="btn btn-primary">{submitLabel}</button>
        {onCancel && <button type="button" className="btn" onClick={onCancel}>Cancel</button>}
      </div>
    </form>
  );
};

interface McpServerSectionProps {
  servers: McpServer[];
  editingName: string | null;
  onEditingChange: (name: string | null) => void;
  onCreate: (body: McpServerCreateBody) => Promise<boolean>;
  onUpdate: (name: string, body: McpServerUpdateBody) => Promise<boolean>;
}

// System servers are read-only: the service answers PUT with 403, so no edit is offered.
export const McpServerSection: React.FC<McpServerSectionProps> = ({ servers, editingName, onEditingChange, onCreate, onUpdate }) => {
  const [addOpen, setAddOpen] = useState(false);
  const editing = servers.find((s) => s.name === editingName && !s.is_system);
  const save = async (values: McpFormValues) => {
    const saved = await onUpdate(values.name, buildMcpUpdateBody(values));
    if (saved) onEditingChange(null);
    return saved;
  };
  if (editing) {
    return <McpServerForm key={editing.name} idPrefix="mcp-edit" initial={mcpFormValuesFromServer(editing)} editing submitLabel="Save MCP" onSubmit={save} onCancel={() => onEditingChange(null)} />;
  }
  if (!addOpen) return <button type="button" className="btn registry-add-toggle" onClick={() => setAddOpen(true)}>+ Add MCP server</button>;
  return <McpServerForm idPrefix="mcp-new" initial={emptyMcpFormValues()} editing={false} submitLabel="+ Add MCP" onSubmit={(v) => onCreate(buildMcpCreateBody(v))} onCancel={() => setAddOpen(false)} />;
};

export const ConnectedMcpServerSection: React.FC<{ editingName: string | null; onEditingChange: (name: string | null) => void }> = (props) => {
  const { state, actions } = useFactory();
  const refuse = () => Promise.resolve(false);
  const hub = actions.hubActions;
  return <McpServerSection servers={state.mcpServers} {...props} onCreate={hub?.createMcpServer ?? refuse} onUpdate={hub?.updateMcpServer ?? refuse} />;
};
