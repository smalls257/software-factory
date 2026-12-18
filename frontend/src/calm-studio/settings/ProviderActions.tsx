import React, { useState } from 'react';

interface Props {
  name: string; canDelete: boolean;
  onVerify: () => void; onRefresh: () => void; onDelete: () => void;
}

/** Delete lives in an overflow menu and needs a second click: it removes registry data. */
export const ProviderActions: React.FC<Props> = ({ name, canDelete, onVerify, onRefresh, onDelete }) => {
  const [menuOpen, setMenuOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const close = () => { setMenuOpen(false); setConfirming(false); };
  return (
    <div className="settings-inline">
      <button type="button" className="btn btn-sm" onClick={onVerify}>Verify Auth</button>
      <button type="button" className="btn btn-sm" onClick={onRefresh}>Refresh Models</button>
      {canDelete && (
        <div className="settings-overflow">
          <button type="button" className="btn btn-sm" aria-haspopup="menu" aria-expanded={menuOpen} aria-label={`More actions for ${name}`} onClick={() => (menuOpen ? close() : setMenuOpen(true))}>⋯</button>
          {menuOpen && (
            <div className="settings-overflow-menu" role="menu">
              {confirming ? (
                <>
                  <span>Delete {name} permanently?</span>
                  <button type="button" role="menuitem" className="btn btn-danger btn-sm" onClick={() => { close(); onDelete(); }}>Yes, delete provider</button>
                  <button type="button" role="menuitem" className="btn btn-sm" onClick={close}>Keep</button>
                </>
              ) : (
                <button type="button" role="menuitem" className="btn btn-danger btn-sm" onClick={() => setConfirming(true)}>Delete provider…</button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
