import {
  useCallback,
  useLayoutEffect,
  useRef,
  type HTMLAttributes,
  type KeyboardEvent,
  type ReactNode,
} from 'react';

export interface RovingGroupProps extends HTMLAttributes<HTMLDivElement> {
  /** Accessible name of the composite. */
  label: string;
  role?: 'group' | 'toolbar' | 'radiogroup' | 'listbox' | 'list';
  /** When true, moving focus with the arrow keys also activates (radio pattern). */
  selectOnFocus?: boolean;
  children: ReactNode;
}

const ITEM = '[data-roving-item]';

/**
 * Composite widget with a single tab stop (roving tabindex). Arrow keys, Home and End move
 * between `[data-roving-item]` descendants. A composite counts as one control in the UX budget,
 * matching how ui-disclosure.md itemises "3 headline controls" or "top-3 precedent cards".
 */
export function RovingGroup({
  label,
  role = 'group',
  selectOnFocus = false,
  children,
  onKeyDown,
  onFocus,
  ...rest
}: RovingGroupProps) {
  const ref = useRef<HTMLDivElement>(null);
  const active = useRef<HTMLElement | null>(null);

  const items = useCallback(
    () =>
      Array.from(ref.current?.querySelectorAll<HTMLElement>(ITEM) ?? []).filter(
        (el) => el.getAttribute('aria-disabled') !== 'true' && !(el as HTMLButtonElement).disabled,
      ),
    [],
  );

  // Sync tabindex after every render: exactly one item is tabbable.
  useLayoutEffect(() => {
    const all = Array.from(ref.current?.querySelectorAll<HTMLElement>(ITEM) ?? []);
    if (all.length === 0) return;
    const list = items();
    let current = active.current && list.includes(active.current) ? active.current : null;
    if (!current) {
      current =
        list.find(
          (el) =>
            el.getAttribute('aria-checked') === 'true' ||
            el.getAttribute('data-state') === 'checked',
        ) ??
        list[0] ??
        all[0] ??
        null;
    }
    active.current = current;
    for (const el of all) el.tabIndex = el === current ? 0 : -1;
  });

  const focusItem = (el: HTMLElement | undefined) => {
    if (!el) return;
    const list = items();
    for (const item of list) item.tabIndex = item === el ? 0 : -1;
    active.current = el;
    el.focus();
    if (selectOnFocus) el.click();
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    onKeyDown?.(event);
    if (event.defaultPrevented) return;
    const target = event.target as HTMLElement;
    if (!target.matches(ITEM)) return;
    const list = items();
    const index = list.indexOf(target);
    if (index < 0) return;
    let next: HTMLElement | undefined;
    switch (event.key) {
      case 'ArrowRight':
      case 'ArrowDown':
        next = list[(index + 1) % list.length];
        break;
      case 'ArrowLeft':
      case 'ArrowUp':
        next = list[(index - 1 + list.length) % list.length];
        break;
      case 'Home':
        next = list[0];
        break;
      case 'End':
        next = list[list.length - 1];
        break;
      default:
        return;
    }
    event.preventDefault();
    focusItem(next);
  };

  return (
    <div
      ref={ref}
      role={role}
      aria-label={label}
      onKeyDown={handleKeyDown}
      onFocus={(event) => {
        onFocus?.(event);
        const target = event.target as HTMLElement;
        if (target.matches(ITEM)) active.current = target;
      }}
      {...rest}
    >
      {children}
    </div>
  );
}
