'use client';
import type { ErrorResult } from '@/types';

interface Props {
  error: ErrorResult;
  onRetryWithPages: (pages: number) => void;
  onDismiss: () => void;
}

export default function ErrorBanner({ error, onRetryWithPages, onDismiss }: Props) {
  const title =
    error.errorType === 'FitError'
      ? 'Layout Impossible'
      : error.errorType === 'ParseError'
      ? 'Parse Failed'
      : error.errorType === 'NetworkError'
      ? 'Connection Error'
      : 'Error';

  return (
    <div className="error-banner fade-in">
      <div className="error-banner-header">
        <span>🚫</span>
        <span>{title}</span>
      </div>

      <div className="error-banner-message">{error.message}</div>

      <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
        {/* One-click retry with the minimum viable page count */}
        {error.errorType === 'FitError' && error.minPages !== null && (
          <button
            id="retry-min-pages-btn"
            className="btn-retry"
            onClick={() => onRetryWithPages(error.minPages!)}
            type="button"
          >
            ↗ Try {error.minPages} page{error.minPages !== 1 ? 's' : ''} instead
          </button>
        )}

        <button
          id="dismiss-error-btn"
          className="btn-secondary"
          onClick={onDismiss}
          type="button"
        >
          × Dismiss
        </button>
      </div>
    </div>
  );
}
