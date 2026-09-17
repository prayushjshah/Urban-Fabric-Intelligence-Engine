import { useEffect, useRef, type KeyboardEvent } from 'react';

export interface BuildingAction {
  id: string;
  label: string;
  onSelect: () => void;
}

/**
 * Floating contextual mini-menu for a selected element (≤ 4 actions, ui-disclosure.md Step 4).
 * Arrow keys move, Enter chooses, Escape closes and returns focus to the model.
 */
export function BuildingMenu({
  title,
  point,
  actions,
  onClose,
}: {
  title: string;
  point: { x: number; y: number };
  actions: BuildingAction[];
  onClose: () => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const limited = actions.slice(0, 4);

  useEffect(() => {
    ref.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
  }, []);

  useEffect(() => {
    const onPointer = (event: PointerEvent) => {
      if (!ref.current?.contains(event.target as Node)) onClose();
    };
    window.addEventListener('pointerdown', onPointer, true);
    return () => window.removeEventListener('pointerdown', onPointer, true);
  }, [onClose]);

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const items = Array.from(ref.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
    const index = items.indexOf(document.activeElement as HTMLElement);
    if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
      event.preventDefault();
      items[(index + 1) % items.length]?.focus();
    } else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') {
      event.preventDefault();
      items[(index - 1 + items.length) % items.length]?.focus();
    } else if (event.key === 'Escape' || event.key === 'Tab') {
      event.preventDefault();
      onClose();
    }
  };

  return (
    <div
      ref={ref}
      className="building-menu"
      role="menu"
      tabIndex={-1}
      aria-label={title}
      style={{ left: point.x, top: point.y }}
      onKeyDown={onKeyDown}
    >
      <p className="building-menu__title" aria-hidden="true">
        {title}
      </p>
      {limited.map((action) => (
        <button
          key={action.id}
          type="button"
          role="menuitem"
          tabIndex={-1}
          className="building-menu__item"
          onClick={() => {
            action.onSelect();
          }}
        >
          {action.label}
        </button>
      ))}
    </div>
  );
}
