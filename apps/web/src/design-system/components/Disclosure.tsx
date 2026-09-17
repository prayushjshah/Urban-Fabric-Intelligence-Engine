import { useId, type ReactNode } from 'react';
import { useDisclosure } from '@/state/disclosure';

export interface DisclosureProps {
  /** Stable key used to remember the expanded state per user. */
  id: string;
  label: ReactNode;
  /** Label while expanded; defaults to `label`. */
  expandedLabel?: ReactNode;
  children: ReactNode;
  className?: string;
  variant?: 'quiet' | 'group';
}

/** One-click disclosure ("Show all", "Add limits"). Expanded state persists per user. */
export function Disclosure({
  id,
  label,
  expandedLabel,
  children,
  className,
  variant = 'quiet',
}: DisclosureProps) {
  const [open, setOpen] = useDisclosure(id);
  const regionId = useId();
  return (
    <div
      className={['ds-disclosure', `ds-disclosure--${variant}`, open ? 'is-open' : '', className]
        .filter(Boolean)
        .join(' ')}
    >
      <button
        type="button"
        className="ds-disclosure__trigger"
        aria-expanded={open}
        aria-controls={regionId}
        onClick={() => setOpen(!open)}
      >
        <span className="ds-disclosure__chevron" aria-hidden="true" />
        {open && expandedLabel ? expandedLabel : label}
      </button>
      <div id={regionId} className="ds-disclosure__panel" hidden={!open}>
        {open ? children : null}
      </div>
    </div>
  );
}
