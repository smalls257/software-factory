import React from 'react';
import { InfoTip } from '../../components/shared/InfoTip';
import { GrowTextarea } from './GrowTextarea';
import { NEUTRAL_TOOL_NAMES, type AgentFormDraft } from './agentFormSerializer';

type Patch = (patch: Partial<AgentFormDraft>) => void;

function splitLines(text: string): string[] {
  return text.split(/[\n,]/).map((p) => p.trim()).filter(Boolean);
}

const SCHEMA_PLACEHOLDER = '{\n  "type": "object",\n  "properties": { "summary": { "type": "string" } },\n  "required": ["summary"]\n}';

export const OutputContractFields: React.FC<{ form: AgentFormDraft; onPatch: Patch }> = ({ form, onPatch }) => (
  <section className="field-group agent-card" aria-labelledby="ag-contract-title">
    <h3 id="ag-contract-title" className="agent-card-title">Output Contract<InfoTip about="output contract" text="How this agent hands back its result so the loop can check it: a submit tool, an output file or a JSON schema. Replies that break the contract are rejected and retried." /></h3>
    <div className="grid-3">
      <div className="field-group"><label className="field-label" htmlFor="ag-submit">Submit tool name</label><input id="ag-submit" className="input mono" value={form.submitTool ?? ''} onChange={(e) => onPatch({ submitTool: e.target.value })} /></div>
      <div className="field-group"><label className="field-label" htmlFor="ag-outfile">Output file</label><input id="ag-outfile" className="input mono" value={form.outputFile ?? ''} onChange={(e) => onPatch({ outputFile: e.target.value })} /></div>
      <div className="field-group"><span className="field-label">Reply checking<InfoTip about="reply checking" text="Tick this only when any reply is fine. Otherwise declare an output contract so bad replies are caught." /></span><label className="chip-toggle agent-accept-toggle" htmlFor="ag-accept"><input id="ag-accept" type="checkbox" checked={!!form.acceptAnyReply} onChange={(e) => onPatch({ acceptAnyReply: e.target.checked })} /> Accept any reply</label></div>
    </div>
    <GrowTextarea
      id="ag-schema" label="Output JSON schema" json minRows={5} value={form.outputSchema ?? ''}
      placeholder={SCHEMA_PLACEHOLDER} hint="Optional. Replies that do not match this JSON Schema are rejected and retried."
      onChange={(outputSchema) => onPatch({ outputSchema })}
    />
  </section>
);

export const ToolsField: React.FC<{ form: AgentFormDraft; onPatch: Patch }> = ({ form, onPatch }) => {
  const selected = form.tools ?? [];
  const toggle = (name: string) => onPatch({ tools: selected.includes(name) ? selected.filter((t) => t !== name) : [...selected, name] });
  return (
    <div className="field-group">
      <span className="field-label">Allowed Tools (none selected = engine default)<InfoTip about="allowed tools" text="The built-in tools this agent may use. Leave all unselected to use the engine default set." /></span>
      <div className="chip-toggle-wrap">
        {NEUTRAL_TOOL_NAMES.map((n) => (
          <button key={n} type="button" className={`chip-toggle${selected.includes(n) ? ' on' : ''}`} onClick={() => toggle(n)}>
            {selected.includes(n) ? '✓ ' : '+ '}{n}
          </button>
        ))}
      </div>
    </div>
  );
};

export const RunLimitFields: React.FC<{ form: AgentFormDraft; onPatch: Patch }> = ({ form, onPatch }) => (
  <>
    <div className="grid-2">
      <div className="field-group"><label className="field-label" htmlFor="ag-retries">Max retries</label><InfoTip about="Max retries" text="How many extra attempts the agent gets after a failed one, such as an invalid or missing report. Unset means none." /><input id="ag-retries" type="number" min={0} className="input" value={form.maxRetries ?? ''} onChange={(e) => onPatch({ maxRetries: e.target.value === '' ? undefined : Number(e.target.value) })} /></div>
      <div className="field-group"><label className="field-label" htmlFor="ag-readonly-paths">Read-only paths (one per line)</label><InfoTip about="read-only paths" text="Folders the agent may read but not change. After it runs, any change inside them is undone." /><textarea id="ag-readonly-paths" className="textarea mono" rows={2} value={(form.readonlyPaths ?? []).join('\n')} onChange={(e) => onPatch({ readonlyPaths: splitLines(e.target.value) })} /></div>
    </div>
    <GrowTextarea id="ag-params" label="Params (JSON list)" json minRows={6} value={form.paramsJson ?? ''} onChange={(paramsJson) => onPatch({ paramsJson })} />
  </>
);
