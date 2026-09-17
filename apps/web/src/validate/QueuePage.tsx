import { useState } from 'react';
import { useNavigate } from 'react-router';
import type { ReviewQueueArea } from '@/api';
import {
  Button,
  Drawer,
  ErrorNotice,
  PrimaryButton,
  RovingGroup,
  SegmentedControl,
} from '@/design-system/components';
import { LAYER_LABELS, LAYERS } from '@/api/validation/layers';
import { HistoryDrawer } from './HistoryDrawer';
import {
  filterQueue,
  plural,
  QUEUE_FILTERS,
  STATUS_WORDS,
  useReviewQueue,
  type QueueFilter,
} from './queries';

const reviewPath = (area: ReviewQueueArea) => `/validate/areas/${area.area_version_id}`;

function AreaRow({ area, onOpen }: { area: ReviewQueueArea; onOpen: () => void }) {
  const full = !area.can_review && !area.mine && area.reviewers >= area.max_reviewers;
  return (
    <button type="button" className="queue-row" data-roving-item="" onClick={onOpen}>
      <span className="queue-row__name">{area.name}</span>
      <span className="queue-row__facts">
        <span>{plural(area.flags_total, 'flag')}</span>
        <span>
          {area.projects_waiting === 0
            ? 'No projects waiting'
            : `${plural(area.projects_waiting, 'project')} waiting`}
        </span>
        <span>
          Reviews {area.reviews_done} of {area.reviews_required}
        </span>
      </span>
      <span className="queue-row__status">
        {full
          ? 'Review panel is full'
          : !area.can_review
            ? 'You reviewed this'
            : STATUS_WORDS[area.status]}
      </span>
    </button>
  );
}

function AreaDetails({
  area,
  onClose,
  onReview,
}: {
  area: ReviewQueueArea | null;
  onClose: () => void;
  onReview: (area: ReviewQueueArea) => void;
}) {
  const [historyOpen, setHistoryOpen] = useState(false);
  return (
    <>
      <Drawer
        open={area !== null && !historyOpen}
        onOpenChange={(open) => !open && onClose()}
        title={area?.name ?? 'Area'}
        description={area ? `${STATUS_WORDS[area.status]}. Flags still open, by layer.` : ''}
      >
        {area ? (
          <div className="area-details">
            <dl className="area-details__facts">
              {LAYERS.map((layer) => (
                <div key={layer}>
                  <dt>{LAYER_LABELS[layer]}</dt>
                  <dd>{plural(area.flags_by_layer[layer], 'flag')}</dd>
                </div>
              ))}
              <div>
                <dt>Projects waiting</dt>
                <dd>{area.projects_waiting}</dd>
              </div>
              <div>
                <dt>Reviewers</dt>
                <dd>
                  {area.reviewers} of {area.max_reviewers}
                </dd>
              </div>
            </dl>
            <div className="area-details__actions">
              <Button variant="quiet" onClick={() => setHistoryOpen(true)}>
                History
              </Button>
              {area.can_review ? (
                <Button onClick={() => onReview(area)}>Review this area</Button>
              ) : null}
            </div>
          </div>
        ) : null}
      </Drawer>
      {area ? (
        <HistoryDrawer
          areaVersionId={area.area_version_id}
          areaName={area.name}
          open={historyOpen}
          onOpenChange={setHistoryOpen}
        />
      ) : null}
    </>
  );
}

/**
 * Validation queue (contracts/ui-validation.md §B). Default (budget 5 + chrome): filter chip,
 * list of areas (name, flags, projects waiting, reviews n/required), primary "Start review" on the
 * most urgent area. One click: area details and history.
 */
export function QueuePage() {
  const navigate = useNavigate();
  const queue = useReviewQueue();
  const [filter, setFilter] = useState<QueueFilter>('all');
  const [details, setDetails] = useState<ReviewQueueArea | null>(null);

  const areas = queue.data ? filterQueue(queue.data.areas, filter) : [];
  const next = areas.find((a) => a.can_review) ?? null;

  return (
    <main className="surface surface--validate" data-surface="" aria-labelledby="queue-title">
      <div className="surface__content surface__content--wide">
        <header className="surface__header">
          <h1 id="queue-title" className="page-title">
            Areas to review
          </h1>
          <p className="page-lead">
            Most urgent first: areas live projects are using, then the oldest.
          </p>
        </header>

        <SegmentedControl
          label="Show"
          value={filter}
          options={QUEUE_FILTERS}
          onChange={setFilter}
        />

        {queue.isError ? (
          <ErrorNotice
            title="The queue couldn't be loaded."
            message="Check your connection, then reload the page."
          />
        ) : queue.isPending ? (
          <p className="muted" role="status">
            Loading the queue…
          </p>
        ) : areas.length === 0 ? (
          <p className="queue-empty">
            {filter === 'all' ? 'Nothing to review right now.' : 'No areas match this filter.'}
          </p>
        ) : (
          <RovingGroup label="Areas to review" className="queue-list">
            {areas.map((area) => (
              <AreaRow key={area.area_version_id} area={area} onOpen={() => setDetails(area)} />
            ))}
          </RovingGroup>
        )}
      </div>

      <footer className="surface__actions">
        <p className="muted queue-next" aria-live="polite">
          {next ? `Next: ${next.name}` : queue.data ? 'Nothing for you to start here.' : ''}
        </p>
        <PrimaryButton
          disabled={!next}
          {...(!next ? { disabledReason: 'There is no area you can start in this list.' } : {})}
          onClick={() => next && navigate(reviewPath(next))}
        >
          Start review
        </PrimaryButton>
      </footer>

      <AreaDetails
        area={details}
        onClose={() => setDetails(null)}
        onReview={(area) => navigate(reviewPath(area))}
      />
    </main>
  );
}
