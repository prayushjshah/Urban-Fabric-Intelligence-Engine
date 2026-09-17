import { useEffect, useId, useRef, useState, type FormEvent } from 'react';
import type { ReviewItem } from '@/api';
import { Button, RovingGroup } from '@/design-system/components';
import { formatItemValue } from './queries';

const FLAG_WORDS: Record<ReviewItem['flags'][number]['kind'], string> = {
  estimated: 'Estimated',
  missing: 'Missing',
  conflict: 'Sources disagree',
  outlier: 'Unusual value',
  sparse: 'Sparse mapping',
  uncertain_jurisdiction: 'Unsure which rules apply',
};

const RESOLUTION_WORDS = { accept: 'Accepted', correct: 'Corrected', reject: 'Rejected' } as const;

export type Decision = 'accept' | 'correct' | 'reject';

function Evidence({ item }: { item: ReviewItem }) {
  const { evidence } = item;
  return (
    <div className="evidence">
      <h3 className="evidence__title">Sources</h3>
      <ul className="evidence__list">
        {evidence.sources.map((s) => (
          <li key={`${s.source}-${s.value}`}>
            <span className="evidence__source">{s.source}</span>: {s.value}
            <span className="evidence__licence">{s.licence}</span>
          </li>
        ))}
      </ul>
      {evidence.method ? (
        <>
          <h3 className="evidence__title">How it was estimated</h3>
          <p>{evidence.method}</p>
        </>
      ) : null}
      {evidence.conflicting_values?.length ? (
        <>
          <h3 className="evidence__title">Conflicting values</h3>
          <ul className="evidence__list">
            {evidence.conflicting_values.map((c) => (
              <li key={`${c.source}-${c.value}`}>
                <span className="evidence__source">{c.source}</span>: {c.value}
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {evidence.photos.length ? (
        <>
          <h3 className="evidence__title">Nearby street photos</h3>
          <div className="evidence__photos">
            {evidence.photos.map((p) => (
              <figure key={p.caption}>
                <img src={p.url} alt={p.caption} width={140} height={90} />
                <figcaption>{p.caption}</figcaption>
              </figure>
            ))}
          </div>
        </>
      ) : null}
      <p className="evidence__raw">Reference: {item.external_ref}</p>
    </div>
  );
}

function CorrectForm({
  item,
  busy,
  onSave,
  onCancel,
}: {
  item: ReviewItem;
  busy: boolean;
  onSave: (value: number | string, reason: string) => void;
  onCancel: () => void;
}) {
  const valueId = useId();
  const input = useRef<HTMLInputElement & HTMLSelectElement>(null);
  const [value, setValue] = useState(String(item.value.value));
  const [reason, setReason] = useState('');
  useEffect(() => input.current?.focus(), []);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (item.value.options) onSave(value, reason.trim());
    else onSave(Number(value), reason.trim());
  };

  const unit = item.value.unit === 'floors' ? 'floors' : item.value.unit;
  return (
    <form className="correct-form" onSubmit={submit}>
      <div className="correct-form__row">
        <label htmlFor={valueId} className="correct-form__label">
          {`Correct ${item.value.label.toLowerCase()}`}
          {unit ? ` (${unit})` : ''}
        </label>
        {item.value.options ? (
          <select
            id={valueId}
            ref={input}
            className="ds-input"
            value={value}
            onChange={(e) => setValue(e.target.value)}
          >
            {item.value.options.map((o) => (
              <option key={o} value={o}>
                {o}
              </option>
            ))}
          </select>
        ) : (
          <input
            id={valueId}
            ref={input}
            className="ds-input correct-form__number"
            type="number"
            inputMode="decimal"
            min={1}
            step={item.value.unit === 'floors' ? 1 : 0.5}
            value={value}
            onChange={(e) => setValue(e.target.value)}
          />
        )}
      </div>
      <label className="correct-form__reason">
        <span>Reason (optional)</span>
        <input
          className="ds-input"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="For example: measured from the sidewalks"
        />
      </label>
      <div className="correct-form__actions">
        <Button variant="quiet" size="sm" onClick={onCancel}>
          Cancel
        </Button>
        <Button size="sm" type="submit" disabled={busy}>
          Save correction
        </Button>
      </div>
    </form>
  );
}

/**
 * The selected item: value with units, a small "estimated" tag, source and the plain flag
 * message. Accept / Correct / Reject share one tab stop. Evidence is one click away.
 */
export function ItemCard({
  item,
  readOnly,
  busy,
  correcting,
  onCorrecting,
  onDecide,
}: {
  item: ReviewItem;
  readOnly: boolean;
  busy: boolean;
  correcting: boolean;
  onCorrecting: (on: boolean) => void;
  onDecide: (decision: Decision, value?: number | string, reason?: string) => void;
}) {
  const [evidenceOpen, setEvidenceOpen] = useState(false);
  const evidenceId = useId();
  const source = item.evidence.sources[0];

  return (
    <section className="item-card" aria-labelledby={`${evidenceId}-title`}>
      <header className="item-card__header">
        <h2 id={`${evidenceId}-title`} className="item-card__title">
          {item.label}
        </h2>
        {item.detail ? <p className="item-card__detail">{item.detail}</p> : null}
      </header>
      <p className="item-card__value">
        <span className="item-card__label">{item.value.label}</span>{' '}
        <strong>{formatItemValue(item.value)}</strong>
        {item.value.estimated ? <span className="estimated-tag">estimated</span> : null}
      </p>
      {source ? (
        <p className="item-card__source">
          Source: {source.source}
          {item.evidence.sources.length > 1 ? ` and ${item.evidence.sources.length - 1} more` : ''}
        </p>
      ) : null}
      {item.flags.map((flag) => (
        <p key={flag.message} className={`item-card__flag is-${flag.severity}`}>
          <span className="item-card__flag-kind">{FLAG_WORDS[flag.kind]}.</span> {flag.message}
        </p>
      ))}
      {item.resolution ? (
        <p className="item-card__resolution" role="status">
          {RESOLUTION_WORDS[item.resolution.action]} by {item.resolution.by.name}
          {item.resolution.action === 'correct' ? ` (${formatItemValue(item.value)})` : ''}.
        </p>
      ) : null}

      {correcting ? (
        <CorrectForm
          item={item}
          busy={busy}
          onCancel={() => onCorrecting(false)}
          onSave={(value, reason) => onDecide('correct', value, reason)}
        />
      ) : (
        <div className="item-card__actions">
          <RovingGroup role="toolbar" label="Decide on this item" className="decision-bar">
            <button
              type="button"
              className="decision-bar__button"
              data-roving-item=""
              aria-keyshortcuts="A"
              aria-disabled={readOnly || busy || undefined}
              onClick={() => !readOnly && !busy && onDecide('accept')}
            >
              Accept
            </button>
            <button
              type="button"
              className="decision-bar__button"
              data-roving-item=""
              aria-keyshortcuts="C"
              aria-disabled={readOnly || busy || undefined}
              onClick={() => !readOnly && !busy && onCorrecting(true)}
            >
              Correct
            </button>
            <button
              type="button"
              className="decision-bar__button"
              data-roving-item=""
              aria-keyshortcuts="R"
              aria-disabled={readOnly || busy || undefined}
              onClick={() => !readOnly && !busy && onDecide('reject')}
            >
              Reject
            </button>
          </RovingGroup>
          <Button
            variant="quiet"
            size="sm"
            aria-expanded={evidenceOpen}
            aria-controls={evidenceId}
            onClick={() => setEvidenceOpen(!evidenceOpen)}
          >
            Evidence
          </Button>
        </div>
      )}
      <div id={evidenceId} hidden={!evidenceOpen || correcting}>
        {evidenceOpen && !correcting ? <Evidence item={item} /> : null}
      </div>
    </section>
  );
}
