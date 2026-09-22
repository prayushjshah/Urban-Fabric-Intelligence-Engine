import { useQuery } from '@tanstack/react-query';
import { useState, type FormEvent } from 'react';
import {
  api,
  ApiError,
  editReplyText,
  isEditReply,
  type DesignIntent,
  type SiteContext,
} from '@/api';
import type { StepProps } from '@/app/JourneyPage';
import { Button, Disclosure, ErrorNotice, PrimaryButton } from '@/design-system/components';
import { sendJourney, useJourney } from '@/journey/store';
import { currentUser } from '@/app/identity';
import { applyValuePatch, type ValueOp } from '@/api/valuePatch';
import { ReadValues } from './review/ReadValues';
import { StepSurface } from './shared/StepSurface';
import { parameterGroups } from './review/parameterGroups';
import { PrecedentCards } from './review/PrecedentCards';
import { precedentFactsQuery } from './review/precedentFacts';
import { canReadAgain } from './review/reading';
import { ReadingNotice } from './review/ReadingNotice';
import { RulesDrawer } from './review/RulesDrawer';
import { CODE_PACK_SHORT, uncheckedSummary } from '@/journey/siteRules';
import { codeCheckQuery, suggestionsQuery } from './describe/siteRulesQueries';
import { NoStatutoryRules } from './shared/NoStatutoryRules';
import { notCovered } from './shared/noRules';
import { provisionalOf, useDataStatus } from '@/features/localData/queries';
import { isExplore } from '@/features/violations/group';

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

const errorText = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.problem.message : fallback;

/**
 * Default view: one quiet line about local rules (clashes count, or which code was checked) with a
 * single "Rules that apply" control. The details live in a one-click drawer.
 *
 * RFC-0018 Explore mode (the intent's own mode): the code is reported against, not applied, so
 * the line never says "checked" or "already handled" for it.
 */
function RulesBanner({
  intent,
  site,
  provisional,
}: {
  intent: DesignIntent;
  site: SiteContext | null;
  provisional: boolean;
}) {
  const [open, setOpen] = useState(false);
  const count = intent.conflicts.length;
  const pack = site?.code_pack;
  const check = useQuery({
    ...codeCheckQuery(site?.id ?? '', {}, site?.status ?? ''),
    enabled: !!site && !!pack && pack.id !== 'generic',
  });
  const coverage = useQuery({ ...suggestionsQuery(site?.id ?? ''), enabled: !!site });
  const choices = intent.conflicts.filter((c) => c.resolution === 'needs_user_choice').length;
  // No statutory rules where the site is (and none chosen): say so plainly, never "checked".
  // The request button takes the place of "Rules that apply" (same budget).
  if (site && (!pack || pack.id === 'generic') && notCovered(coverage.data?.jurisdiction)) {
    if (choices === 0) {
      return (
        <div className="rules-banner rules-banner--attention" data-testid="rules-banner">
          <NoStatutoryRules siteId={site.id} className="rules-banner__no-rules" />
          {provisional ? (
            <p className="rules-banner__text">Based on provisional local data.</p>
          ) : null}
        </div>
      );
    }
  }
  if (count === 0 && !pack && !provisional) return null;
  const code =
    pack && pack.id !== 'generic' ? (CODE_PACK_SHORT[pack.id] ?? pack.id) : 'your own limits';
  // Constitution V: a limit that could not be checked is never reported as "checked".
  const unchecked = uncheckedSummary(check.data);
  const explore = isExplore(intent) && !!pack && pack.id !== 'generic';
  const reported = intent.conflicts.filter((c) => c.resolution === 'reported_as_baseline').length;
  const handled = count - reported;
  const exploreLabel = [
    `Explore mode: reported against ${code}, not applied.`,
    reported > 0
      ? `Your brief goes beyond it on ${reported} point${reported === 1 ? '' : 's'}.`
      : null,
    handled > 0
      ? `${handled} clash${handled === 1 ? '' : 'es'} with your limits, already handled.`
      : null,
    unchecked ? `${sentence(unchecked)} need site details.` : null,
  ]
    .filter(Boolean)
    .join(' ');
  const label =
    choices > 0
      ? `${choices} choice${choices === 1 ? '' : 's'} to make before generating.`
      : explore
        ? exploreLabel
        : unchecked
          ? `Partly checked against ${code}: ${unchecked} need site details.`
          : count > 0
            ? `${count} clash${count === 1 ? '' : 'es'} with local rules, already handled.`
            : `Checked against ${code}.`;
  // Feature 002 (FR-022): mention provisional local data only when it applies.
  const text = provisional ? `${label} Based on provisional local data.` : label;
  return (
    <div
      className={`rules-banner${choices > 0 || unchecked || provisional ? ' rules-banner--attention' : ''}`}
    >
      <p className="rules-banner__text">{text}</p>
      <Button variant="quiet" size="sm" onClick={() => setOpen(true)}>
        {pack ? 'Rules that apply' : 'See the clashes'}
      </Button>
      <RulesDrawer open={open} onOpenChange={setOpen} intent={intent} site={site} />
    </div>
  );
}

function AllParameters({ intent }: { intent: DesignIntent }) {
  return (
    <Disclosure
      id="review.all-parameters"
      label="Show all parameters"
      expandedLabel="Hide parameters"
    >
      <div className="param-groups">
        {parameterGroups(intent).map((group) => (
          <Disclosure
            key={group.id}
            id={`review.group.${group.id}`}
            label={group.title}
            variant="group"
          >
            <dl className="param-list">
              {group.rows.slice(0, 3).map((row) => (
                <div key={row.label} className="param-row">
                  <dt>{row.label}</dt>
                  <dd>{row.value}</dd>
                </div>
              ))}
            </dl>
            {group.rows.length > 3 ? (
              <Disclosure
                id={`review.group.${group.id}.more`}
                label={`Show ${group.rows.length - 3} more`}
              >
                <dl className="param-list">
                  {group.rows.slice(3).map((row) => (
                    <div key={row.label} className="param-row">
                      <dt>{row.label}</dt>
                      <dd>{row.value}</dd>
                    </div>
                  ))}
                </dl>
              </Disclosure>
            ) : null}
          </Disclosure>
        ))}
      </div>
    </Disclosure>
  );
}

/**
 * Step 2 — Review. Default (budget 6 + chrome): character summary, the read values (FSI, tallest,
 * blocks, open space, car access, uses) as one list editable in place, top-3
 * precedent cards, rules banner (clashes count + one "Rules that apply" control; only when there
 * are clashes or a code was applied), "Edit by typing", primary "Generate". When the brief was
 * read without the language model, one quiet line under the summary says so; "Read again" is
 * offered only when trying again can help (then it stands in for "Show all parameters").
 */
export function ReviewStep({ projectId }: StepProps) {
  const journey = useJourney(projectId);
  const intent = journey?.context.intent;
  const [editText, setEditText] = useState('');
  const [pending, setPending] = useState(false);
  const [status, setStatus] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [rereading, setRereading] = useState(false);
  const dataStatus = useDataStatus(projectId);
  const facts = useQuery(precedentFactsQuery(intent?.precedents ?? []));

  if (!intent) return null;
  const fallback = journey?.context.readingFallback ?? null;
  // "Read again" takes the place of "Show all parameters" while it is offered, so the screen stays
  // within its 9-control maximum (ui-disclosure.md); the parameters return with the fuller reading.
  const retryOffered = canReadAgain(fallback);

  const applyEdit = async (
    edit: Parameters<typeof api.editIntent>[1],
    optimistic?: DesignIntent,
  ) => {
    if (optimistic) sendJourney(projectId, { type: 'INTENT_UPDATED', intent: optimistic });
    setPending(true);
    setError(null);
    try {
      const child = await api.editIntent(intent.id, edit);
      if (isEditReply(child)) {
        // a clarifying question or nothing could change: the intent stays as it is
        if (optimistic) sendJourney(projectId, { type: 'INTENT_UPDATED', intent });
        setStatus(editReplyText(child));
        return false;
      }
      sendJourney(projectId, { type: 'INTENT_UPDATED', intent: child });
      setStatus(child.change_summary ?? 'Updated.');
      return true;
    } catch (e) {
      if (optimistic) sendJourney(projectId, { type: 'INTENT_UPDATED', intent });
      setError(errorText(e, "That change didn't go through. Try again."));
      return false;
    } finally {
      setPending(false);
    }
  };

  // A value edited in place on Review: the server makes it the user's own (caps, locks and
  // dependencies respected) and returns the child intent.
  const onValues = (ops: ValueOp[]) => {
    if (pending) return;
    const optimistic: DesignIntent = structuredClone(intent);
    applyValuePatch(optimistic, ops, {
      source: 'user',
      user_ref: { user_id: currentUser.id },
      note: 'Changed on Review.',
    });
    void applyEdit({ patch: ops }, optimistic);
  };

  const onTyped = async (event: FormEvent) => {
    event.preventDefault();
    if (!editText.trim() || pending) return;
    if (await applyEdit({ text: editText.trim() })) setEditText('');
  };

  const onWeight = (sampleId: string, weight: number) => {
    const next = structuredClone(intent);
    next.precedents = next.precedents.map((p) => (p.sample_id === sampleId ? { ...p, weight } : p));
    sendJourney(projectId, { type: 'INTENT_UPDATED', intent: next });
    setStatus('Blend updated.');
  };

  const onRemove = (sampleId: string) => {
    const next = structuredClone(intent);
    const removed = next.precedents.find((p) => p.sample_id === sampleId);
    next.precedents = next.precedents.filter((p) => p.sample_id !== sampleId);
    sendJourney(projectId, { type: 'INTENT_UPDATED', intent: next });
    setStatus(`${removed?.name ?? 'Place'} removed from the blend.`);
  };

  const readAgain = async () => {
    const briefId = journey?.context.briefId;
    const siteId = journey?.context.site?.id;
    if (!briefId || !siteId || rereading) return;
    setRereading(true);
    setError(null);
    try {
      const { reading_fallback, ...fresh } = await api.interpretIntent({
        brief_id: briefId,
        site_id: siteId,
      });
      sendJourney(projectId, {
        type: 'INTENT_REREAD',
        intent: fresh,
        readingFallback: reading_fallback ?? null,
      });
      setStatus(
        reading_fallback
          ? 'Still read with basic understanding. Try again in a little while.'
          : 'Read again with full understanding.',
      );
    } catch (e) {
      setError(errorText(e, "We couldn't read the brief again just now. Try again in a moment."));
    } finally {
      setRereading(false);
    }
  };

  const generate = async () => {
    setConfirming(true);
    setError(null);
    try {
      const confirmed = await api.confirmIntent(intent.id);
      sendJourney(projectId, {
        type: 'CONFIRM',
        intent: { ...intent, ...confirmed, status: 'confirmed' },
      });
    } catch (e) {
      setError(errorText(e, "We couldn't start generating. Try again in a moment."));
      setConfirming(false);
    }
  };

  return (
    <StepSurface
      step="review"
      title="Here's how we read your brief"
      lead={
        <>
          <p className="summary-sentence">{intent.summary}</p>
          {intent.assumptions.length ? (
            <p className="assumptions">Assuming: {intent.assumptions.join(' ')}</p>
          ) : null}
          {fallback ? (
            <ReadingNotice
              fallback={fallback}
              busy={rereading}
              onReadAgain={() => void readAgain()}
            />
          ) : null}
        </>
      }
      secondary={
        <Button
          variant="quiet"
          onClick={() => sendJourney(projectId, { type: 'GO_TO', step: 'describe' })}
        >
          Back to brief
        </Button>
      }
      primary={
        <PrimaryButton busy={confirming} onClick={generate}>
          Generate
        </PrimaryButton>
      }
    >
      <div className="review">
        <RulesBanner
          intent={intent}
          site={journey?.context.site ?? null}
          provisional={provisionalOf(dataStatus.data)}
        />
        {error ? <ErrorNotice title="Something didn't update." message={error} /> : null}

        <section aria-labelledby="headline-title" className="review__headline">
          <h2 id="headline-title" className="section-title">
            The essentials
          </h2>
          <ReadValues intent={intent} busy={pending} onCommit={onValues} />
        </section>

        <PrecedentCards
          precedents={intent.precedents}
          facts={facts.data}
          onWeight={onWeight}
          onRemove={onRemove}
        />

        <form className="edit-by-typing" onSubmit={onTyped}>
          <label htmlFor="edit-by-typing" className="section-title">
            Edit by typing
          </label>
          <input
            id="edit-by-typing"
            className="ds-input ds-input--lg"
            data-slash-focus=""
            placeholder="For example: make the streets a little wider"
            value={editText}
            onChange={(e) => setEditText(e.target.value)}
            aria-describedby="edit-status"
            enterKeyHint="send"
            autoComplete="off"
          />
          <p id="edit-status" className="edit-status" role="status" aria-live="polite">
            {pending ? 'Updating…' : status || 'Press Enter to apply.'}
          </p>
        </form>

        {retryOffered ? null : <AllParameters intent={intent} />}
      </div>
    </StepSurface>
  );
}
