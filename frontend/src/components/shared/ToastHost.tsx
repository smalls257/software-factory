import React, { useEffect } from 'react';
import { X } from 'lucide-react';
import { useFactory } from '../../state/useFactoryStore';

const AUTO_DISMISS_MS = 3800;

export const ToastHost: React.FC = () => {
  const { state, actions } = useFactory();
  const oldestToastId = state.toasts[0]?.id ?? null;

  useEffect(() => {
    if (!oldestToastId) return;
    const timer = window.setTimeout(() => {
      actions.dismissToast(oldestToastId);
    }, AUTO_DISMISS_MS);
    return () => window.clearTimeout(timer);
  }, [oldestToastId, actions]);

  if (state.toasts.length === 0) return null;

  return (
    <div className="fc-toast-host" aria-live="polite">
      {state.toasts.map((toast) => (
        <div key={toast.id} className={`fc-toast fc-toast--${toast.tone}`}>
          <span>{toast.message}</span>
          <button
            type="button"
            className="fc-icon-btn"
            aria-label="Dismiss notification"
            onClick={() => actions.dismissToast(toast.id)}
          >
            <X size={13} />
          </button>
        </div>
      ))}
    </div>
  );
};
