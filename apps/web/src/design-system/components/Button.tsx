import type { ButtonHTMLAttributes, ReactNode, Ref } from 'react';

type Variant = 'secondary' | 'quiet';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: 'md' | 'sm';
  icon?: ReactNode;
  ref?: Ref<HTMLButtonElement>;
}

/** Secondary or quiet (text-like) action. Never the screen's primary action. */
export function Button({
  variant = 'secondary',
  size = 'md',
  icon,
  className,
  children,
  type = 'button',
  ref,
  ...rest
}: ButtonProps) {
  return (
    <button
      ref={ref}
      type={type}
      className={['ds-button', `ds-button--${variant}`, `ds-button--${size}`, className]
        .filter(Boolean)
        .join(' ')}
      {...rest}
    >
      {icon ? (
        <span className="ds-button__icon" aria-hidden="true">
          {icon}
        </span>
      ) : null}
      {children}
    </button>
  );
}

export interface PrimaryButtonProps extends Omit<
  ButtonHTMLAttributes<HTMLButtonElement>,
  'disabled'
> {
  /** Uses aria-disabled so the action stays discoverable by keyboard and screen readers. */
  disabled?: boolean;
  busy?: boolean;
  /** Explains why the button is disabled (announced via aria-describedby). */
  disabledReason?: string;
  ref?: Ref<HTMLButtonElement>;
}

/**
 * The single primary action of a screen. Renders `data-primary="true"` so CI can assert
 * exactly one per route (ui-disclosure.md). Placed bottom-right of the step surface.
 */
export function PrimaryButton({
  disabled = false,
  busy = false,
  disabledReason,
  className,
  children,
  onClick,
  type = 'button',
  ref,
  ...rest
}: PrimaryButtonProps) {
  const inert = disabled || busy;
  const reasonId = disabledReason && disabled ? 'primary-disabled-reason' : undefined;
  return (
    <>
      <button
        ref={ref}
        type={type}
        data-primary="true"
        aria-disabled={inert || undefined}
        aria-busy={busy || undefined}
        aria-describedby={reasonId}
        className={['ds-button', 'ds-button--primary', className].filter(Boolean).join(' ')}
        onClick={(e) => {
          if (inert) {
            e.preventDefault();
            return;
          }
          onClick?.(e);
        }}
        {...rest}
      >
        {busy ? <span className="ds-spinner" aria-hidden="true" /> : null}
        {children}
      </button>
      {reasonId ? (
        <span id={reasonId} className="visually-hidden">
          {disabledReason}
        </span>
      ) : null}
    </>
  );
}
