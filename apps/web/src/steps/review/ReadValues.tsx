import type { DesignIntent } from '@pingala/schema';
import { useEffect, useId, useRef, useState, type FocusEvent, type KeyboardEvent } from 'react';
import type { ValueOp } from '@/api/valuePatch';
import { RovingGroup } from '@/design-system/components';
import { readRows, type ReadRow } from './valueRows';

/**
 * Review's read values as one composite control (one tab stop; arrow keys, Home and End move).
 * Enter, F2 or a click turns one row into an inline editor; Enter or leaving it with a change
 * applies, Escape cancels. Only one row edits at a time.
 */
export function ReadValues({
  intent,
  busy,
  onCommit,
}: {
  intent: DesignIntent;
  busy: boolean;
  onCommit: (ops: ValueOp[]) => void;
}) {
  const rows = readRows(intent);
  const [editing, setEditing] = useState<ReadRow['key'] | null>(null);
  const refocus = useRef<ReadRow['key'] | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const helpId = useId();

  // Back on the row after Enter / Escape, and keep it the list's one tab stop.
  useEffect(() => {
    const key = refocus.current;
    if (!key || editing) return;
    refocus.current = null;
    const list = listRef.current;
    const target = list?.querySelector<HTMLElement>(`[data-row="${key}"]`);
    if (list && target) {
      for (const item of list.querySelectorAll<HTMLElement>('[data-roving-item]')) {
        item.tabIndex = item === target ? 0 : -1;
      }
      target.focus();
    }
  }, [editing]);

  const start = (key: ReadRow['key']) => {
    if (!busy) setEditing(key);
  };

  const finish = (row: ReadRow, values: Record<string, string> | null, back: boolean) => {
    const ops = values ? row.toPatch(values) : null;
    setEditing(null);
    if (back) refocus.current = row.key;
    if (ops) onCommit(ops);
  };

  return (
    <>
      <p id={helpId} className="visually-hidden">
        Press Enter to change a value.
      </p>
      <div ref={listRef}>
        <RovingGroup role="list" label="The essentials" className="read-values">
          {rows.map((row) => (
            <div key={row.key} role="listitem" className="read-row">
              {editing === row.key ? (
                <RowEditor row={row} onDone={(values, back) => finish(row, values, back)} />
              ) : (
                <button
                  type="button"
                  className="read-row__button"
                  data-roving-item=""
                  data-row={row.key}
                  aria-label={`${row.label}: ${row.value}${row.hint ? `, ${row.hint}` : ''}`}
                  aria-describedby={helpId}
                  onClick={() => start(row.key)}
                  onKeyDown={(event) => {
                    if (event.key === 'F2') {
                      event.preventDefault();
                      start(row.key);
                    }
                  }}
                >
                  <span className="read-row__label">{row.label}</span>
                  <span className="read-row__value">{row.value}</span>
                  {row.hint ? <span className="read-row__hint">{row.hint}</span> : null}
                </button>
              )}
            </div>
          ))}
        </RovingGroup>
      </div>
    </>
  );
}

const UNIT_NAMES: Record<string, string> = { m: 'metres', 'm²': 'square metres', '%': 'percent' };

function RowEditor({
  row,
  onDone,
}: {
  row: ReadRow;
  /** values = null cancels; back = return focus to the row. */
  onDone: (values: Record<string, string> | null, back: boolean) => void;
}) {
  const [values, setValues] = useState<Record<string, string>>(() =>
    Object.fromEntries(row.fields.map((f) => [f.id, f.initial])),
  );
  const ref = useRef<HTMLDivElement>(null);
  const done = useRef(false);
  const baseId = useId();

  useEffect(() => {
    const first = ref.current?.querySelector<HTMLInputElement | HTMLSelectElement>('input, select');
    first?.focus();
    if (first instanceof HTMLInputElement) first.select();
  }, []);

  const end = (commit: boolean, back: boolean) => {
    if (done.current) return;
    done.current = true;
    onDone(commit ? values : null, back);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === 'Enter') {
      event.preventDefault();
      end(true, true);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      end(false, true);
    }
  };

  const onBlur = (event: FocusEvent<HTMLDivElement>) => {
    const next = event.relatedTarget as Node | null;
    if (next && ref.current?.contains(next)) return;
    const changed = row.fields.some((f) => values[f.id] !== f.initial);
    end(changed, false);
  };

  return (
    // Enter / Escape bubble here from the fields inside (not an interactive element itself).
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions
    <div
      ref={ref}
      className="read-row__editor"
      role="group"
      aria-label={`Change ${row.label.toLowerCase()}`}
      onKeyDown={onKeyDown}
      onBlur={onBlur}
    >
      {row.fields.map((field) => {
        const id = `${baseId}-${field.id}`;
        return (
          <span key={field.id} className="read-row__field">
            <label htmlFor={id} className="read-row__field-label">
              {field.label}
              {field.unit ? (
                <span className="visually-hidden"> in {UNIT_NAMES[field.unit] ?? field.unit}</span>
              ) : null}
            </label>
            {field.kind === 'select' ? (
              <select
                id={id}
                className="ds-input read-row__select"
                value={values[field.id]}
                onChange={(e) => setValues((v) => ({ ...v, [field.id]: e.target.value }))}
              >
                {field.options?.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            ) : (
              <input
                id={id}
                className="ds-input read-row__input"
                type="text"
                inputMode="decimal"
                autoComplete="off"
                enterKeyHint="done"
                value={values[field.id]}
                onChange={(e) => setValues((v) => ({ ...v, [field.id]: e.target.value }))}
              />
            )}
            {field.unit ? (
              <span className="read-row__unit" aria-hidden="true">
                {field.unit}
              </span>
            ) : null}
          </span>
        );
      })}
      <span className="read-row__keys" aria-hidden="true">
        Enter to apply · Esc to cancel
      </span>
    </div>
  );
}
