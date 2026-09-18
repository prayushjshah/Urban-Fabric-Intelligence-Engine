import { useId } from 'react';
import type { PrecedentPlace } from '@/api';
import { Disclosure, ErrorNotice, PrimaryButton } from '@/design-system/components';
import { formatFact, headlineFacts } from '@/steps/review/precedentFacts';
import { PlanPreview } from './PlanPreview';
import { regionLabel, statusNote, tagLabel } from './places';
import { usePlaceDetail } from './queries';

const METRIC_LABELS: Record<string, [string, string]> = {
  'form.network.intersection_density': ['Intersections', 'per km²'],
  'form.block.mean_area': ['Typical block', 'm²'],
  'form.fsi': ['Built intensity (FSI)', ''],
  'form.open_space.ratio': ['Open space', 'share'],
  'form.height.mean': ['Average height', 'm'],
  'form.height.max': ['Tallest building', 'm'],
  'form.building.coverage': ['Ground coverage', 'share'],
  'form.street.median_width': ['Typical street width', 'm'],
  'form.street.hw_ratio': ['Street enclosure (height : width)', ''],
  'form.network.orientation_entropy': ['Street direction variety', ''],
  'form.block.shape_compactness': ['Block compactness', ''],
};

function metricLine(analysisId: string, value: number, estimated: boolean): string {
  const [label, unit] = METRIC_LABELS[analysisId] ?? [
    analysisId.split('.').slice(1).join(' ').replace(/_/g, ' '),
    '',
  ];
  return formatFact({ analysis_id: analysisId, label, value, unit, estimated });
}

export interface PlaceCardProps {
  place: PrecedentPlace;
  busy: boolean;
  error: string | null;
  onUse: () => void;
  onClose: () => void;
  /** Where "Use in a brief" puts the place: the project the designer came from, or a new one. */
  target: 'current' | 'new';
}

/**
 * Side card for one place (US5): name, where it is, up to four headline facts, a small plan and a
 * plain data-status note — one primary action, "Use in a brief". Everything else one click away.
 */
export function PlaceCard({ place, busy, error, onUse, onClose, target }: PlaceCardProps) {
  const titleId = useId();
  const detail = usePlaceDetail(place.sample_id);
  const match = detail.data?.match;
  const facts = headlineFacts(match);
  const metrics = (match?.metrics ?? []).filter((m) => typeof m.scalar === 'number');

  return (
    <aside className="place-card" aria-labelledby={titleId} data-testid="place-card">
      <header className="place-card__header">
        <div>
          <h2 id={titleId} className="place-card__title">
            {place.display_name}
          </h2>
          <p className="place-card__where">
            {place.city} · {regionLabel(place.region)}
          </p>
        </div>
        <button type="button" className="ds-icon-button" aria-label="Close" onClick={onClose}>
          <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
            <path
              d="M3.5 3.5l9 9m0-9l-9 9"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
            />
          </svg>
        </button>
      </header>

      <p
        className={`place-card__status place-card__status--${place.data_status}`}
        data-testid="place-status"
      >
        <span className="place-card__status-dot" aria-hidden="true" />
        {statusNote(place)}
      </p>

      <div className="place-card__body">
        {detail.isPending ? (
          <p className="muted" role="status">
            Loading this place…
          </p>
        ) : detail.isError ? (
          <ErrorNotice
            title="This place didn't load."
            message="Check your connection, then pick the place again."
          />
        ) : (
          <>
            {detail.data?.preview ? (
              <PlanPreview preview={detail.data.preview} />
            ) : (
              <p className="place-card__no-plan muted">No plan preview for this place yet.</p>
            )}
            {facts.length ? (
              <ul className="place-card__facts" aria-label="Headline facts">
                {facts.map((f) => (
                  <li key={f}>{f}</li>
                ))}
              </ul>
            ) : (
              <p className="muted">No measured facts yet.</p>
            )}
            {place.style_tags.length ? (
              <p className="place-card__tags">{place.style_tags.map(tagLabel).join(' · ')}</p>
            ) : null}
            {metrics.length > facts.length ? (
              <Disclosure id="explore.all-measurements" label="All measurements">
                <ul className="place-card__metrics">
                  {metrics.map((m) => (
                    <li key={m.analysis_id}>
                      {metricLine(m.analysis_id, m.scalar as number, !!m.estimated)}
                    </li>
                  ))}
                </ul>
              </Disclosure>
            ) : null}
          </>
        )}
      </div>

      {error ? <ErrorNotice title="The brief wasn't started." message={error} /> : null}
      <footer className="place-card__actions">
        <p className="place-card__hint muted">
          {target === 'current'
            ? 'Adds this place to your brief as a reference.'
            : 'Starts a new project with this place as a reference.'}
        </p>
        <PrimaryButton busy={busy} onClick={onUse}>
          Use in a brief
        </PrimaryButton>
      </footer>
    </aside>
  );
}
