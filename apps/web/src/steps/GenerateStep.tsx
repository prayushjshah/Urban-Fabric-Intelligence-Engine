import { useEffect, useMemo } from 'react';
import { api, GENERATION_STAGES, STAGE_COUNT, stageLabel } from '@/api';
import { deriveVariant } from '@/api/mock';
import type { StepProps } from '@/app/JourneyPage';
import { Button, Disclosure, ErrorNotice } from '@/design-system/components';
import { cancelGeneration, ensureGeneration, retryGeneration } from '@/journey/generation';
import { sendJourney, useJourney } from '@/journey/store';
import { LazyModelView as ModelView } from '@/viewer/LazyModelView';

/**
 * Step 3 — Generate. The model builds up stage by stage with plain-language progress. No primary
 * action while running ("Cancel" is secondary); advances to Refine automatically.
 */
export function GenerateStep({ projectId }: StepProps) {
  const journey = useJourney(projectId);
  const ctx = journey?.context;
  const intent = ctx?.intent ?? null;

  useEffect(() => {
    ensureGeneration(projectId);
  }, [projectId]);

  // Preview geometry that fills in as stages complete. The live service streams partial geometry;
  // the mock previews the fixture layout for this intent.
  const preview = useMemo(
    () => (intent && api.mode === 'mock' ? deriveVariant(intent) : null),
    [intent],
  );

  if (!ctx || !intent) return null;
  const { status, stage, error, note } = ctx.generation;
  const shownStage = Math.max(1, stage);
  const failed = status === 'failed';

  return (
    <main
      className="surface surface--generate"
      data-surface=""
      data-step="generate"
      aria-labelledby="generate-title"
    >
      <div className="generate__stage">
        {preview ? (
          <ModelView
            variant={preview}
            boundary={ctx.site?.boundary ?? null}
            surroundings={ctx.site?.context ?? null}
            stage={stage}
            label="Your district, building up"
          />
        ) : (
          <div className="generate__placeholder" aria-hidden="true" />
        )}
      </div>

      <div className="generate__panel">
        <h1 id="generate-title" className="visually-hidden">
          Generating your district
        </h1>
        {failed ? (
          <ErrorNotice
            title="Generation didn't finish."
            message={error ?? 'Your brief and settings are safe. Try again.'}
            action={
              <div className="inline-actions">
                <Button
                  variant="quiet"
                  onClick={() => sendJourney(projectId, { type: 'GO_TO', step: 'review' })}
                >
                  Back to review
                </Button>
                <Button onClick={() => retryGeneration(projectId)}>Try again</Button>
              </div>
            }
          />
        ) : (
          <>
            <div className="progress" role="status" aria-live="polite">
              <p className="progress__label">{stageLabel(shownStage)}</p>
              <p className="progress__count">
                {shownStage} of {STAGE_COUNT}
              </p>
            </div>
            <div
              className="progress__bar"
              role="progressbar"
              aria-label="Generation progress"
              aria-valuemin={0}
              aria-valuemax={STAGE_COUNT}
              aria-valuenow={stage}
            >
              <span style={{ width: `${(stage / STAGE_COUNT) * 100}%` }} />
            </div>
            {/* Not a new control: one line of text, replaced (not added) while we are waiting on
                a server that went away, so the screen never looks stuck. */}
            <p className="progress__note muted" data-testid="generate-note">
              {note ?? "You can leave this page — we'll keep working."}
            </p>
            <div className="generate__actions">
              <Disclosure id="generate.stages" label="Stage details">
                <ol className="stage-list">
                  {GENERATION_STAGES.map((label, i) => {
                    const n = i + 1;
                    const state =
                      n < shownStage || stage === STAGE_COUNT
                        ? 'done'
                        : n === shownStage
                          ? 'current'
                          : 'upcoming';
                    return (
                      <li key={label} className={`stage-list__item is-${state}`}>
                        {label.replace('…', '')}
                        <span className="visually-hidden">
                          {state === 'done'
                            ? ' (done)'
                            : state === 'current'
                              ? ' (in progress)'
                              : ''}
                        </span>
                      </li>
                    );
                  })}
                </ol>
              </Disclosure>
              <Button variant="secondary" onClick={() => cancelGeneration(projectId)}>
                Cancel
              </Button>
            </div>
          </>
        )}
      </div>
    </main>
  );
}
