import { useEffect, useRef, useState, type KeyboardEvent } from 'react';
import type { EditOption } from '@/api';

interface EditChoicesProps {
  /** The question the options answer (the list's accessible name). */
  labelledBy: string;
  options: EditOption[];
  /** Apply this option (its pre-validated values). */
  onChoose: (option: EditOption) => void;
  /** "Something else…": answer in your own words in the chat box. */
  onSomethingElse: () => void;
  /** Escape: set the question aside. */
  onDismiss: () => void;
  disabled?: boolean;
}

/**
 * The transient choice list of an ambiguous chat edit (e.g. "less dense": fewer taller buildings,
 * lower and spread out, or simply less built): 2–4 options with a one-line description, and
 * "Something else…" to answer in your own words. Shown only while a question is pending
 * (contracts/ui-disclosure.md: a transient choice surface, one tab stop, not part of the default
 * view). Keyboard: arrow keys (and Home/End) move, Enter chooses, Escape dismisses. Focus lands on
 * the first option that can apply.
 */
export function EditChoices({
  labelledBy,
  options,
  onChoose,
  onSomethingElse,
  onDismiss,
  disabled = false,
}: EditChoicesProps) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const firstEnabled = Math.max(
    0,
    options.findIndex((o) => !o.disabled),
  );
  const [active, setActive] = useState(firstEnabled);
  const count = options.length + 1; // the options and "Something else…"

  useEffect(() => {
    // focusing makes it the active option (onFocus); a new question remounts the list (key)
    refs.current[firstEnabled]?.focus();
  }, [options, firstEnabled]);

  const move = (to: number) => {
    const index = (to + count) % count;
    setActive(index);
    refs.current[index]?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>) => {
    switch (event.key) {
      case 'Escape':
        event.preventDefault();
        onDismiss();
        break;
      case 'ArrowDown':
      case 'ArrowRight':
        event.preventDefault();
        move(active + 1);
        break;
      case 'ArrowUp':
      case 'ArrowLeft':
        event.preventDefault();
        move(active - 1);
        break;
      case 'Home':
        event.preventDefault();
        move(0);
        break;
      case 'End':
        event.preventDefault();
        move(count - 1);
        break;
      default:
    }
  };

  return (
    <div className="edit-choices" role="group" aria-labelledby={labelledBy}>
      {options.map((option, index) => {
        const blocked = option.disabled === true;
        return (
          <button
            key={option.id}
            ref={(el) => {
              refs.current[index] = el;
            }}
            type="button"
            className="edit-choices__option"
            tabIndex={index === active ? 0 : -1}
            aria-disabled={blocked || disabled || undefined}
            onFocus={() => setActive(index)}
            onKeyDown={onKeyDown}
            onClick={() => {
              if (!blocked && !disabled) onChoose(option);
            }}
          >
            <span className="edit-choices__label">{option.label}</span>
            <span className="edit-choices__description">
              {blocked
                ? `Not possible here: ${option.reason ?? 'nothing would change.'}`
                : option.description}
            </span>
          </button>
        );
      })}
      <button
        ref={(el) => {
          refs.current[options.length] = el;
        }}
        type="button"
        className="edit-choices__option edit-choices__option--other"
        tabIndex={active === options.length ? 0 : -1}
        onFocus={() => setActive(options.length)}
        onKeyDown={onKeyDown}
        onClick={onSomethingElse}
      >
        <span className="edit-choices__label">Something else…</span>
      </button>
    </div>
  );
}
