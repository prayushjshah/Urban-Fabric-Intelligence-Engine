import { useId, type ReactNode } from 'react';

/**
 * Layout for a journey step: content, then an action bar whose primary action sits bottom-right
 * (consistent placement, ui-disclosure.md).
 */
export function StepSurface({
  step,
  title,
  lead,
  children,
  secondary,
  primary,
  wide = false,
}: {
  step: string;
  title: string;
  lead?: ReactNode;
  children: ReactNode;
  secondary?: ReactNode;
  primary?: ReactNode;
  wide?: boolean;
}) {
  const titleId = useId();
  return (
    <main
      className={`surface surface--${step}`}
      data-surface=""
      data-step={step}
      aria-labelledby={titleId}
    >
      <div className={`surface__content${wide ? ' surface__content--wide' : ''}`}>
        <header className="surface__header">
          <h1 id={titleId} className="page-title">
            {title}
          </h1>
          {lead ? <div className="page-lead">{lead}</div> : null}
        </header>
        {children}
      </div>
      {secondary || primary ? (
        <footer className="surface__actions">
          <div className="surface__secondary">{secondary}</div>
          {primary}
        </footer>
      ) : null}
    </main>
  );
}
