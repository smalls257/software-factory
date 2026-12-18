import React from 'react';
import { AlertTriangle, X } from 'lucide-react';
import type { ApiErrorPayload } from '../../core/platformTypes';
import type { ResourceKey } from '../../state/storeTypes';
import { useFactory } from '../../state/useFactoryStore';

export interface ErrorBannerProps {
  resources?: ResourceKey[];
}

export const ErrorBanner: React.FC<ErrorBannerProps> = ({ resources }) => {
  const { state, actions } = useFactory();
  const entries = (Object.entries(state.errors) as Array<[ResourceKey, ApiErrorPayload | undefined]>)
    .filter((entry): entry is [ResourceKey, ApiErrorPayload] => Boolean(entry[1]))
    .filter(([key]) => !resources || resources.includes(key));

  if (entries.length === 0) return null;

  return (
    <div className="fc-error-banner" role="alert" aria-live="polite">
      {entries.map(([resource, err]) => (
        <div key={resource} className="fc-error-banner__item">
          <AlertTriangle size={14} aria-hidden="true" />
          <span className="fc-error-banner__resource">{resource}</span>
          <code className="fc-error-banner__endpoint">
            {err.status === 0 ? 'NET' : err.status} {err.endpoint}
          </code>
          <span className="fc-error-banner__detail">{err.detail}</span>
          <button
            type="button"
            className="fc-icon-btn"
            aria-label={`Dismiss ${resource} error`}
            onClick={() => actions.clearError(resource)}
          >
            <X size={13} />
          </button>
        </div>
      ))}
    </div>
  );
};
