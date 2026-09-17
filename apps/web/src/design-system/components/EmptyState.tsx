import type { ReactNode } from 'react';

export interface EmptyStateProps {
  /** One sentence stating the single next step. */
  message: string;
  /** The one action. */
  action: ReactNode;
  illustration?: ReactNode;
}

export function EmptyState({ message, action, illustration }: EmptyStateProps) {
  return (
    <div className="ds-empty">
      {illustration ? (
        <div className="ds-empty__art" aria-hidden="true">
          {illustration}
        </div>
      ) : null}
      <p className="ds-empty__message">{message}</p>
      <div className="ds-empty__action">{action}</div>
    </div>
  );
}
