import type { ReactNode } from 'react';

export interface ErrorNoticeProps {
  /** What happened, in plain words. */
  title: string;
  /** What to do next. */
  message: string;
  action?: ReactNode;
}

/** Plain-language error: what happened + what to do. Never a stack trace. */
export function ErrorNotice({ title, message, action }: ErrorNoticeProps) {
  return (
    <div className="ds-error" role="alert">
      <svg className="ds-error__icon" width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
        <circle cx="9" cy="9" r="7.5" fill="none" stroke="currentColor" strokeWidth="1.5" />
        <path d="M9 5v5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        <circle cx="9" cy="12.6" r="0.9" fill="currentColor" />
      </svg>
      <div className="ds-error__text">
        <p className="ds-error__title">{title}</p>
        <p className="ds-error__message">{message}</p>
      </div>
      {action ? <div className="ds-error__action">{action}</div> : null}
    </div>
  );
}
