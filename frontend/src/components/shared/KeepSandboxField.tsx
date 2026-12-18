import React from 'react';

export const KeepSandboxField: React.FC<{ checked: boolean; onChange: (keep: boolean) => void }> = ({ checked, onChange }) => (
  <div className="fc-field">
    <label>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /> Keep the Codespace if the run fails
    </label>
    <small>The Codespace is deleted automatically after 24 hours, or released from the run's card.</small>
  </div>
);
