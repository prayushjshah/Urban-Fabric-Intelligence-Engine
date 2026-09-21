import * as Dialog from '@radix-ui/react-dialog';
import { useQueries } from '@tanstack/react-query';
import { useMemo } from 'react';
import type { MultiPolygon, SiteContext } from '@pingala/schema';
import { api, type OptionSummary, type Polygon } from '@/api';
import { Button, ErrorNotice } from '@/design-system/components';
import {
  beyondBaseline,
  intensityText,
  rulesText,
  score,
  SUB_SCORES,
  withVariantFacts,
} from '@/features/variants/format';
import { formatArea } from '@/steps/shared/labels';
import { usePreferences } from '@/state/preferences';
import { createCameraSync } from '@/viewer/cameraSync';
import { LazyModelView as ModelView } from '@/viewer/LazyModelView';
import { differenceSummary } from './differences';
import './compare.css';

/**
 * Compare 2–3 options side by side (US4, from the options gallery): synced 3D views — orbit one
 * and the others follow — the headline numbers, and a short plain-language difference summary.
 * Controls: Close plus one "Use this" per option (≤ 4).
 */
export function CompareView({
  open,
  onOpenChange,
  options: listed,
  boundary,
  surroundings = null,
  currentVariantId,
  onUse,
  busyId,
  error,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  options: OptionSummary[];
  boundary: Polygon | MultiPolygon | null;
  /** Existing surroundings of the site, drawn around each option. */
  surroundings?: SiteContext['context'] | null;
  currentVariantId: string;
  onUse: (option: OptionSummary) => void;
  busyId: string | null;
  error: string | null;
}) {
  const units = usePreferences((s) => s.units);
  const sync = useMemo(() => createCameraSync(), []);
  const variants = useQueries({
    queries: listed.map((o) => ({
      queryKey: ['variant', o.variant_id],
      queryFn: () => api.getVariant(o.variant_id),
      staleTime: Infinity,
      enabled: open,
    })),
  });
  const options = listed.map((o, i) => withVariantFacts(o, variants[i]?.data));
  const lines = differenceSummary(options);

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="ds-drawer__overlay" />
        <Dialog.Content className="compare" aria-describedby="compare-summary">
          <header className="compare__header">
            <Dialog.Title className="compare__title">Compare {options.length} options</Dialog.Title>
            <Dialog.Close className="ds-icon-button" aria-label="Close">
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
                <path
                  d="M3.5 3.5l9 9m0-9l-9 9"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                />
              </svg>
            </Dialog.Close>
          </header>
          <section id="compare-summary" className="compare__summary" aria-label="What’s different">
            <h3 className="compare__summary-title">What’s different</h3>
            <ul>
              {lines.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </section>
          {error ? <ErrorNotice title="That option wasn't applied." message={error} /> : null}
          <div className={`compare__grid compare__grid--${options.length}`}>
            {options.map((option, i) => {
              const variant = variants[i]?.data;
              const current = option.variant_id === currentVariantId;
              return (
                <article
                  key={option.variant_id}
                  className="compare__column"
                  aria-label={option.label}
                >
                  <div className="compare__head">
                    <h4 className="compare__name">
                      {option.label}
                      {current ? <span className="option-card__tag">Current</span> : null}
                      {!option.passed ? (
                        <span className="option-card__tag option-card__tag--warning">
                          {rulesText(option)}
                        </span>
                      ) : beyondBaseline(option) ? (
                        <span className="option-card__tag option-card__tag--baseline">
                          {rulesText(option)}
                        </span>
                      ) : null}
                    </h4>
                    {current ? null : (
                      <Button
                        size="sm"
                        disabled={busyId !== null}
                        onClick={() => onUse(option)}
                        aria-label={`Use this: ${option.label}`}
                      >
                        {busyId === option.variant_id ? (
                          <span className="ds-spinner" aria-hidden="true" />
                        ) : null}
                        Use this
                      </Button>
                    )}
                  </div>
                  <div className="compare__view">
                    {variant ? (
                      <ModelView
                        variant={variant}
                        boundary={boundary}
                        surroundings={surroundings}
                        orbit
                        sync={sync}
                        label={`3D model of ${option.label}`}
                      />
                    ) : (
                      <div className="model-view" aria-busy="true" />
                    )}
                  </div>
                  <dl className="compare__facts">
                    <div className="compare__fact compare__fact--overall">
                      <dt>Overall</dt>
                      <dd>{score(option.scores.overall)}</dd>
                    </div>
                    {SUB_SCORES.map((s) => (
                      <div key={s.key} className="compare__fact">
                        <dt>{s.label}</dt>
                        <dd>
                          <span className="option-card__bar" aria-hidden="true">
                            <span style={{ width: `${score(option.scores[s.key])}%` }} />
                          </span>
                          {score(option.scores[s.key])}
                        </dd>
                      </div>
                    ))}
                    <div className="compare__fact">
                      <dt>Built intensity</dt>
                      <dd>{intensityText(option)}</dd>
                    </div>
                    <div className="compare__fact">
                      <dt>Built area</dt>
                      <dd>{formatArea(option.built_area_m2, units)}</dd>
                    </div>
                    <div className="compare__fact">
                      <dt>Open space</dt>
                      <dd>{score(option.open_space_ratio)}% of the site</dd>
                    </div>
                    <div className="compare__fact">
                      <dt>Local rules</dt>
                      <dd>{rulesText(option)}</dd>
                    </div>
                  </dl>
                  {current ? (
                    <p className="compare__current muted">This is your current design.</p>
                  ) : null}
                </article>
              );
            })}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
