import * as Menu from '@radix-ui/react-dropdown-menu';
import { useQueryClient } from '@tanstack/react-query';
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router';
import {
  api,
  ApiError,
  type ReviewAreaDetail,
  type ReviewItem,
  type ReviewLayer,
  type ReviewOutcome,
} from '@/api';
import { LAYER_LABELS, LAYERS } from '@/api/validation/layers';
import { Button, PrimaryButton, RovingGroup } from '@/design-system/components';
import { HistoryDrawer } from './HistoryDrawer';
import { ItemCard, type Decision } from './ItemCard';
import { formatItemValue, plural, useLayerItems, useReviewArea, validateKeys } from './queries';
import type { Imagery } from './ReviewMap';
import { needsDecision } from '@/api/validation/flags';

const ReviewMap = lazy(() => import('./ReviewMap'));

const errorText = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.problem.message : fallback;

const IMAGERY_LABELS: Record<Imagery, string> = {
  map: 'Map',
  satellite: 'Satellite 10 m',
  photos: 'Street photos',
};

function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  return !!el?.closest('input, textarea, select, [contenteditable="true"]');
}

/** A calm full-screen state with one primary action (panel full, already reviewed, verified). */
function ReviewState({ title, message }: { title: string; message: string }) {
  const navigate = useNavigate();
  return (
    <main
      className="surface surface--centered"
      data-surface=""
      aria-labelledby="review-state-title"
    >
      <div className="surface__content review-state">
        <h1 id="review-state-title" className="page-title">
          {title}
        </h1>
        <p className="page-lead">{message}</p>
      </div>
      <footer className="surface__actions">
        <span />
        <PrimaryButton onClick={() => navigate('/validate')}>Back to queue</PrimaryButton>
      </footer>
    </main>
  );
}

function ItemOption({
  item,
  selected,
  onSelect,
}: {
  item: ReviewItem;
  selected: boolean;
  onSelect: () => void;
}) {
  const state = item.resolution
    ? { accept: 'Accepted', correct: 'Corrected', reject: 'Rejected' }[item.resolution.action]
    : needsDecision(item)
      ? 'Flagged'
      : '';
  return (
    <div
      id={`item-${item.id}`}
      role="option"
      aria-selected={selected}
      data-roving-item=""
      tabIndex={-1}
      data-state={selected ? 'checked' : undefined}
      className={`item-option${selected ? ' is-selected' : ''}${needsDecision(item) ? ' is-flagged' : ''}${item.resolution ? ' is-resolved' : ''}`}
      onClick={onSelect}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onSelect();
        }
      }}
    >
      <span className="item-option__name">{item.label}</span>
      <span className="item-option__value">
        {formatItemValue(item.value)}
        {item.value.estimated ? ' · estimated' : ''}
      </span>
      {state ? <span className="item-option__state">{state}</span> : null}
    </div>
  );
}

function ReviewsIndicator({ area }: { area: ReviewAreaDetail }) {
  const approvals = area.reviews.filter((r) => r.outcome === 'approved').length;
  const kind = area.my_role === 'first_review' ? 'First review' : 'Second review';
  return (
    <p className="reviews-indicator">
      <span>
        Reviews {approvals} of {area.required_reviews}
      </span>
      <span aria-hidden="true"> · </span>
      <span>{kind}</span>
      <span aria-hidden="true"> · </span>
      <span>
        Reviewers {area.reviews.length} of {area.max_reviewers}
      </span>
    </p>
  );
}

/**
 * Area review (contracts/ui-validation.md §B). Full map on the left; one layer panel on the right.
 * Default (budget 9 including chrome): layer stepper, flagged-first item list, item card with
 * Accept / Correct / Reject and "Evidence", "Accept all unflagged", "More" (imagery, history) and
 * the primary action. Keyboard: A accept, C correct, R reject, J/K next/previous flagged item.
 */
export function AreaReview() {
  const { areaVersionId = '' } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const area = useReviewArea(areaVersionId);

  const [chosenLayer, setLayer] = useState<ReviewLayer | null>(null);
  const [lease, setLease] = useState<{ layer: ReviewLayer; ok: boolean; message?: string } | null>(
    null,
  );
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [correcting, setCorrecting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<ReviewOutcome | null>(null);
  const [imagery, setImagery] = useState<Imagery>('map');
  const [historyOpen, setHistoryOpen] = useState(false);
  const [flagging, setFlagging] = useState(false);
  const [flagNotes, setFlagNotes] = useState('');
  const flagInput = useRef<HTMLTextAreaElement>(null);

  const role = area.data?.my_role;
  const reviewing = role === 'first_review' || role === 'later_review';

  // Start on the first layer the validator hasn't reviewed yet.
  const layer: ReviewLayer | null =
    chosenLayer ??
    (area.data
      ? (area.data.layers.find((l) => l.review_state !== 'reviewed')?.layer ?? 'code')
      : null);

  // Take the layer's lease (one editor per layer); others see who holds it.
  useEffect(() => {
    if (!layer || !reviewing || outcome) return;
    let cancelled = false;
    api
      .claimLayer(areaVersionId, layer)
      .then(() => !cancelled && setLease({ layer, ok: true }))
      .catch((e) => {
        if (!cancelled) {
          setLease({
            layer,
            ok: false,
            message: errorText(e, "This layer couldn't be opened for changes. Try again."),
          });
        }
      })
      .finally(() => {
        if (!cancelled)
          void queryClient.invalidateQueries({ queryKey: validateKeys.area(areaVersionId) });
      });
    return () => {
      cancelled = true;
    };
  }, [areaVersionId, layer, reviewing, outcome, queryClient]);

  const items = useLayerItems(areaVersionId, layer ?? 'streets', !!layer && !!area.data);
  const list = useMemo(() => items.data?.items ?? [], [items.data]);
  const selected = list.find((i) => i.id === selectedId) ?? list[0] ?? null;
  const flagged = list.filter(needsDecision);
  const openFlags = flagged.filter((i) => !i.resolution).length;
  const unflaggedOpen = list.filter((i) => !needsDecision(i) && !i.resolution);
  const layerState = area.data?.layers.find((l) => l.layer === layer);
  const readOnly = !reviewing || !lease?.ok || lease.layer !== layer || !!outcome;
  const isLast = layer === LAYERS[LAYERS.length - 1];

  const refresh = useCallback(
    () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: validateKeys.area(areaVersionId) }),
        layer
          ? queryClient.invalidateQueries({ queryKey: validateKeys.items(areaVersionId, layer) })
          : Promise.resolve(),
        queryClient.invalidateQueries({ queryKey: validateKeys.queue }),
      ]),
    [queryClient, areaVersionId, layer],
  );

  const run = async (work: () => Promise<void>, fallback: string) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(errorText(e, fallback));
    } finally {
      setBusy(false);
    }
  };

  const select = useCallback((id: string) => {
    setSelectedId(id);
    setCorrecting(false);
    document.getElementById(`item-${id}`)?.scrollIntoView({ block: 'nearest' });
  }, []);

  const moveFlag = useCallback(
    (step: 1 | -1) => {
      const pool = flagged.length ? flagged : list;
      if (!pool.length) return;
      const index = pool.findIndex((i) => i.id === selected?.id);
      const next = pool[(index + step + pool.length) % pool.length];
      if (next) select(next.id);
    },
    [flagged, list, selected, select],
  );

  const decide = async (decision: Decision, value?: number | string, reason?: string) => {
    if (!selected || !layer || readOnly) return;
    const target = selected;
    await run(async () => {
      await api.validationAction(areaVersionId, {
        layer,
        item_ids: [target.id],
        action: decision,
        ...(decision === 'correct' && value !== undefined
          ? { after: { [target.value.key]: value } }
          : {}),
        ...(reason ? { reason } : {}),
      });
      setCorrecting(false);
      await refresh();
      const verb = { accept: 'Accepted', correct: 'Corrected', reject: 'Rejected' }[decision];
      setStatus(`${verb} ${target.label}.`);
      // Move on to the next flagged item still waiting for a decision.
      const next = list.find((i) => i.id !== target.id && needsDecision(i) && !i.resolution);
      if (next) select(next.id);
    }, "That decision wasn't saved. Try again.");
  };

  const acceptUnflagged = () =>
    run(async () => {
      if (!layer || !unflaggedOpen.length) return;
      await api.validationAction(areaVersionId, {
        layer,
        item_ids: unflaggedOpen.map((i) => i.id),
        action: 'accept',
      });
      await refresh();
      setStatus(`Accepted ${plural(unflaggedOpen.length, 'unflagged item')}.`);
    }, "Those items weren't accepted. Try again.");

  const markReviewed = () =>
    run(async () => {
      if (!layer) return;
      await api.completeLayer(areaVersionId, layer);
      await refresh();
      const next = LAYERS[LAYERS.indexOf(layer) + 1];
      setStatus(`${LAYER_LABELS[layer]} marked reviewed.`);
      if (next) {
        setLayer(next);
        setSelectedId(null);
      }
    }, "The layer wasn't marked reviewed. Try again.");

  const submit = (outcomeKind: 'approved' | 'flagged') =>
    run(async () => {
      if (!layer || !area.data) return;
      if (
        outcomeKind === 'approved' &&
        area.data.my_role === 'first_review' &&
        layerState?.review_state !== 'reviewed'
      ) {
        await api.completeLayer(areaVersionId, layer);
      }
      const result = await api.submitReview(areaVersionId, {
        outcome: outcomeKind,
        ...(outcomeKind === 'flagged' ? { notes: flagNotes.trim() } : {}),
      });
      setOutcome(result);
      setFlagging(false);
      setStatus(result.message);
      await queryClient.invalidateQueries({ queryKey: validateKeys.all });
    }, "Your review wasn't sent. Try again.");

  // Keyboard: A accept, C correct, R reject, J/K next/previous flagged item.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      if (isTyping(event.target)) return;
      if (document.querySelector('[role="dialog"], [role="menu"]')) return;
      const key = event.key.toLowerCase();
      if (key === 'j' || key === 'k') {
        event.preventDefault();
        moveFlag(key === 'j' ? 1 : -1);
      } else if (!readOnly && !busy && selected) {
        if (key === 'a') {
          event.preventDefault();
          void decide('accept');
        } else if (key === 'r') {
          event.preventDefault();
          void decide('reject');
        } else if (key === 'c') {
          event.preventDefault();
          setCorrecting(true);
        }
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  useEffect(() => {
    if (flagging) flagInput.current?.focus();
  }, [flagging]);

  if (area.isPending) {
    return (
      <main className="surface surface--centered" data-surface="" aria-busy="true">
        <h1 className="visually-hidden">Loading the area</h1>
        <p className="muted validate-loading" role="status">
          Loading the area…
        </p>
      </main>
    );
  }
  if (area.isError) {
    return (
      <ReviewState
        title="We couldn't open that area"
        message={errorText(
          area.error,
          'It may have been verified or removed. Pick another area from the queue.',
        )}
      />
    );
  }
  const detail = area.data;
  if (!outcome && detail.my_role === 'panel_full') {
    return (
      <ReviewState
        title="The review panel is full"
        message={`${detail.max_reviewers} validators are already reviewing ${detail.name}. Pick another area from the queue.`}
      />
    );
  }
  if (!outcome && detail.my_role === 'already_reviewed') {
    return (
      <ReviewState
        title="You've reviewed this area"
        message={`The next review of ${detail.name} must come from a different validator. Reviews ${detail.reviews.filter((r) => r.outcome === 'approved').length} of ${detail.required_reviews}.`}
      />
    );
  }
  if (!outcome && detail.my_role === 'merged') {
    return (
      <ReviewState
        title="This area is verified"
        message={`${detail.name} is already part of the main library.`}
      />
    );
  }
  if (!layer) return null;

  const laterReview = detail.my_role === 'later_review';
  const otherLayersDone = LAYERS.filter((l) => l !== layer).every(
    (l) => detail.layers.find((s) => s.layer === l)?.review_state === 'reviewed',
  );

  let primary;
  if (outcome) {
    primary = <PrimaryButton onClick={() => navigate('/validate')}>Back to queue</PrimaryButton>;
  } else if (flagging) {
    primary = (
      <PrimaryButton
        busy={busy}
        disabled={!flagNotes.trim()}
        {...(!flagNotes.trim() ? { disabledReason: 'Say what the problem is first.' } : {})}
        onClick={() => submit('flagged')}
      >
        Send flag
      </PrimaryButton>
    );
  } else if (isLast && laterReview) {
    primary = (
      <PrimaryButton busy={busy} onClick={() => submit('approved')}>
        Confirm
      </PrimaryButton>
    );
  } else if (isLast) {
    const reason = readOnly
      ? (lease?.message ?? 'This layer is not open for changes.')
      : openFlags > 0
        ? `Decide on ${plural(openFlags, 'flagged item')} first.`
        : !otherLayersDone
          ? 'Mark every layer reviewed first.'
          : undefined;
    primary = (
      <PrimaryButton
        busy={busy}
        disabled={!!reason}
        {...(reason ? { disabledReason: reason } : {})}
        onClick={() => submit('approved')}
      >
        Approve area
      </PrimaryButton>
    );
  } else {
    const reason = readOnly
      ? (lease?.message ?? 'This layer is not open for changes.')
      : openFlags > 0
        ? `Decide on ${plural(openFlags, 'flagged item')} first.`
        : undefined;
    primary = (
      <PrimaryButton
        busy={busy}
        disabled={!!reason}
        {...(reason ? { disabledReason: reason } : {})}
        onClick={markReviewed}
      >
        Mark layer reviewed
      </PrimaryButton>
    );
  }

  return (
    <main className="surface surface--review-area" data-surface="" aria-labelledby="area-title">
      <div className="review-area">
        <section className="review-area__map" aria-label="Map of the area">
          <Suspense fallback={<div className="review-map review-map--loading" />}>
            <ReviewMap
              area={detail}
              items={list}
              selectedId={selected?.id ?? null}
              imagery={imagery}
              onSelect={select}
            />
          </Suspense>
          <p className="review-map__caption">
            {IMAGERY_LABELS[imagery]}
            {imagery === 'satellite' ? ' (placeholder until imagery arrives)' : ''} · Map data:
            OpenStreetMap contributors, Overture Maps
          </p>
          {imagery === 'photos' ? (
            <div className="review-map__photos">
              {selected?.evidence.photos.length ? (
                selected.evidence.photos.map((p) => (
                  <figure key={p.caption}>
                    <img src={p.url} alt={p.caption} width={280} height={180} />
                    <figcaption>{p.caption}</figcaption>
                  </figure>
                ))
              ) : (
                <p>No street photos near this item.</p>
              )}
            </div>
          ) : null}
        </section>

        <div className="review-area__panel">
          <header className="review-area__header">
            <div>
              <h1 id="area-title" className="review-area__title">
                {detail.name}
              </h1>
              <ReviewsIndicator area={detail} />
            </div>
            <Menu.Root modal={false}>
              <Menu.Trigger className="ds-button ds-button--quiet ds-button--sm">More</Menu.Trigger>
              <Menu.Portal>
                <Menu.Content className="menu" align="end" sideOffset={6}>
                  <Menu.Label className="menu__label">Imagery</Menu.Label>
                  <Menu.RadioGroup value={imagery} onValueChange={(v) => setImagery(v as Imagery)}>
                    {(Object.keys(IMAGERY_LABELS) as Imagery[]).map((value) => (
                      <Menu.RadioItem
                        key={value}
                        className="menu__item menu__item--radio"
                        value={value}
                      >
                        <Menu.ItemIndicator className="menu__check">●</Menu.ItemIndicator>
                        {IMAGERY_LABELS[value]}
                      </Menu.RadioItem>
                    ))}
                  </Menu.RadioGroup>
                  <Menu.Separator className="menu__separator" />
                  <Menu.Item className="menu__item" onSelect={() => setHistoryOpen(true)}>
                    Area history
                  </Menu.Item>
                  <Menu.Item className="menu__item" onSelect={() => navigate('/validate')}>
                    Back to queue
                  </Menu.Item>
                </Menu.Content>
              </Menu.Portal>
            </Menu.Root>
          </header>

          <RovingGroup label="Layers" className="layer-stepper">
            {detail.layers.map((l, index) => (
              <button
                key={l.layer}
                type="button"
                data-roving-item=""
                aria-current={l.layer === layer ? 'step' : undefined}
                className={`layer-stepper__step${l.layer === layer ? ' is-current' : ''}${l.review_state === 'reviewed' ? ' is-done' : ''}`}
                onClick={() => {
                  if (l.layer === layer) return;
                  if (lease?.ok && layer)
                    void api.releaseLayer(areaVersionId, layer).catch(() => undefined);
                  setLease(null);
                  setLayer(l.layer);
                  setSelectedId(null);
                  setCorrecting(false);
                  setFlagging(false);
                }}
              >
                <span className="layer-stepper__dot" aria-hidden="true">
                  {l.review_state === 'reviewed' ? '✓' : index + 1}
                </span>
                {l.label}
                {l.review_state === 'reviewed' ? (
                  <span className="visually-hidden"> (reviewed)</span>
                ) : null}
              </button>
            ))}
          </RovingGroup>

          {lease && !lease.ok && lease.layer === layer ? (
            <p className="lease-note">{lease.message}</p>
          ) : null}
          {error ? (
            <p className="review-error" role="alert">
              {error}
            </p>
          ) : null}

          <p className="layer-summary">
            {items.isPending
              ? 'Loading items…'
              : `${plural(openFlags, 'flag')} to decide · ${plural(list.length, 'item')}`}
            <span className="layer-summary__keys">
              {' '}
              · Keys: J/K move, A accept, C correct, R reject
            </span>
          </p>

          {list.length ? (
            <RovingGroup
              role="listbox"
              label={`${LAYER_LABELS[layer]} items, flagged first`}
              className="item-list"
              selectOnFocus
            >
              {list.map((item) => (
                <ItemOption
                  key={item.id}
                  item={item}
                  selected={item.id === selected?.id}
                  onSelect={() => select(item.id)}
                />
              ))}
            </RovingGroup>
          ) : null}

          {selected ? (
            <ItemCard
              key={selected.id}
              item={selected}
              readOnly={readOnly}
              busy={busy}
              correcting={correcting}
              onCorrecting={setCorrecting}
              onDecide={(decision, value, reason) => void decide(decision, value, reason)}
            />
          ) : null}

          {flagging ? (
            <label className="flag-form">
              <span>
                What's wrong? The area goes back to review and designers using it are told.
              </span>
              <textarea
                ref={flagInput}
                className="ds-textarea"
                rows={3}
                value={flagNotes}
                onChange={(e) => setFlagNotes(e.target.value)}
              />
            </label>
          ) : null}

          <p className="review-status" role="status" aria-live="polite">
            {outcome?.message ?? status}
          </p>

          <footer className="review-area__actions">
            <div className="review-area__secondary">
              {!outcome && flagging ? (
                <Button variant="quiet" onClick={() => setFlagging(false)}>
                  Cancel
                </Button>
              ) : null}
              {!outcome && !flagging && isLast && laterReview ? (
                <Button variant="secondary" onClick={() => setFlagging(true)} disabled={busy}>
                  Flag a problem
                </Button>
              ) : null}
              {!outcome && !flagging && unflaggedOpen.length > 0 && !readOnly ? (
                <Button variant="secondary" onClick={acceptUnflagged} disabled={busy}>
                  Accept all unflagged
                </Button>
              ) : null}
            </div>
            {primary}
          </footer>
        </div>
      </div>

      <HistoryDrawer
        areaVersionId={areaVersionId}
        areaName={detail.name}
        open={historyOpen}
        onOpenChange={setHistoryOpen}
      />
    </main>
  );
}
