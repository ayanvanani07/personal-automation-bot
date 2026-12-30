import './UI.css';

interface ErrorStateProps {
  title?: string;
  message: string;
  retryLabel?: string;
  onRetry?: () => void;
}

export function ErrorState({
  title = 'Unable to Load Workspace Data',
  message,
  retryLabel = 'Retry',
  onRetry,
}: ErrorStateProps) {
  return (
    <div className="ui-error" role="alert">
      <h3 className="ui-error__title">{title}</h3>
      <p className="ui-error__message">{message}</p>
      {onRetry && (
        <button type="button" className="ui-btn" onClick={onRetry}>
          {retryLabel}
        </button>
      )}
    </div>
  );
}
