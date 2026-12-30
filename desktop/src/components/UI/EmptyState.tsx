import './UI.css';

interface EmptyStateProps {
  title: string;
  description: string;
  actionLabel?: string;
  onAction?: () => void;
}

export function EmptyState({ title, description, actionLabel, onAction }: EmptyStateProps) {
  return (
    <div className="ui-empty" role="status">
      <h3 className="ui-empty__title">{title}</h3>
      <p className="ui-empty__message">{description}</p>
      {actionLabel && onAction && (
        <button type="button" className="ui-btn ui-btn--primary" onClick={onAction}>
          {actionLabel}
        </button>
      )}
    </div>
  );
}
