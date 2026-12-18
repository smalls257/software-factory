import React, { useMemo, useState } from 'react';
import { ChoiceSelect } from '../../components/shared/ChoiceSelect';
import { InfoTip } from '../../components/shared/InfoTip';
import type { FieldType } from '../../core/catalogTypes';
import { useFactory } from '../../state/useFactoryStore';

const FIELD_TYPES: ReadonlyArray<FieldType> = ['string', 'number', 'boolean', 'array', 'object'];

export interface StateFieldsDrawerProps {
  onClose: () => void;
}

export const StateFieldsDrawer: React.FC<StateFieldsDrawerProps> = ({ onClose }) => {
  const { state, actions } = useFactory();
  const [name, setName] = useState('');
  const [fieldType, setFieldType] = useState<FieldType>('string');
  const [description, setDescription] = useState('');
  const [filter, setFilter] = useState('');

  const filteredFields = useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return state.stateFields;
    return state.stateFields.filter(
      (sf) =>
        sf.name.toLowerCase().includes(q) ||
        sf.field_type.toLowerCase().includes(q) ||
        sf.description.toLowerCase().includes(q),
    );
  }, [state.stateFields, filter]);

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanName = name.trim().replace(/[^a-zA-Z0-9_]/g, '_');
    if (!cleanName) return;
    const ok = await actions.createStateField({
      name: cleanName,
      field_type: fieldType,
      description: description.trim() || undefined,
    });
    if (ok) {
      setName('');
      setDescription('');
    }
  };

  return (
    <aside className="detail-drawer" aria-label="Registered state fields">
      <div className="drawer-head">
        <div>
          <h2 style={{ margin: 0, fontSize: 15 }}>State Fields ({state.stateFields.length})<InfoTip about="state fields" text="State is the data a run carries from step to step, such as error or pr_url. Registering a field name and type lets steps and arrow conditions use it." /></h2>
          <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 3 }}>
            Register shared loop state fields to prevent unknown-field validation rejections.
          </div>
        </div>
        <button type="button" className="drawer-close" aria-label="Close state fields" onClick={onClose}>
          ×
        </button>
      </div>

      <div className="drawer-body">
        <form
          onSubmit={(e) => void handleRegister(e)}
          className="calm-card"
          style={{ padding: 12, marginBottom: 14, background: 'var(--surface-subtle)' }}
        >
          <div className="field-label" style={{ marginBottom: 8 }}>Register State Field</div>
          <div className="grid-2" style={{ marginBottom: 8 }}>
            <input
              className="input mono"
              aria-label="State field name"
              placeholder="field_name"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            <ChoiceSelect
              label="State field type" value={fieldType}
              options={FIELD_TYPES.map((ft) => ({ value: ft, label: ft }))}
              onChange={(next) => setFieldType(next as FieldType)}
            />
          </div>
          <input
            className="input"
            aria-label="State field description"
            placeholder="Describe what nodes read or write to this field…"
            style={{ marginBottom: 8 }}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
          <button
            type="submit"
            className="btn btn-primary btn-sm"
            style={{ width: '100%' }}
            disabled={!name.trim() || Boolean(state.loading.stateFields)}
          >
            + Register State Field
          </button>
        </form>

        <input
          className="input"
          type="search"
          aria-label="Filter state fields"
          placeholder="Filter registered state fields…"
          style={{ marginBottom: 10 }}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />

        {filteredFields.length === 0 ? (
          <div style={{ fontSize: 12.5, color: 'var(--muted)', textAlign: 'center', padding: 14 }}>
            No matching state fields registered.
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {filteredFields.map((sf) => (
              <div
                key={sf.id || sf.name}
                style={{
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  padding: '8px 10px',
                  background: 'var(--surface)',
                }}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
                  <strong className="mono">{sf.name}</strong>
                  <span className="pill mono">{sf.field_type}</span>
                </div>
                {sf.description && (
                  <div style={{ fontSize: 12, color: 'var(--muted)', marginTop: 3 }}>{sf.description}</div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </aside>
  );
};
