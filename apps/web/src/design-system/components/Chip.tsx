import type { ReactNode } from 'react';

export interface ChipProps {
  children: ReactNode;
  tone?: 'neutral' | 'accent' | 'warning';
  /** When `onPressedChange` is provided the chip is a toggle button; otherwise static text. */
  pressed?: boolean;
  onPressedChange?: (pressed: boolean) => void;
  title?: string;
}

export function Chip({ children, tone = 'neutral', pressed, onPressedChange, title }: ChipProps) {
  const cls = ['ds-chip', `ds-chip--${tone}`, pressed ? 'is-pressed' : '']
    .filter(Boolean)
    .join(' ');
  if (onPressedChange) {
    return (
      <button
        type="button"
        className={cls}
        aria-pressed={pressed ?? false}
        title={title}
        onClick={() => onPressedChange(!pressed)}
      >
        {children}
      </button>
    );
  }
  return (
    <span className={cls} title={title}>
      {children}
    </span>
  );
}
