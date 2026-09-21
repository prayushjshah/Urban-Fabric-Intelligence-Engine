import { useCallback, useId, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  api,
  ApiError,
  isEditReply,
  splitChangeSummary,
  stageLabel,
  type DesignIntent,
  type EditFollowUp,
  type EditOption,
  type OptionSummary,
} from '@/api';
import { EditChoices } from './refine/EditChoices';
import type { StepProps } from '@/app/JourneyPage';
import { Button, ErrorNotice, PrimaryButton, SegmentedControl } from '@/design-system/components';
import { runJob } from '@/journey/generation';
import { getJourney, sendJourney, useJourney } from '@/journey/store';
import { useDisclosure } from '@/state/disclosure';
import { usePreferences } from '@/state/preferences';
import { LazyModelView as ModelView } from '@/viewer/LazyModelView';
import { variantForPreview, type PreviewKey } from '@/viewer/previews';
import { BuildingMenu } from './refine/BuildingMenu';
import { WhyDrawer } from './refine/WhyDrawer';
import { HeadlineControls, type HeadlineKey } from './shared/HeadlineControls';
import { headlineSentence, PREVIEW_OPTIONS, previewCaption, summaryNumbers } from './shared/labels';
import { provisionalOf, useDataStatus } from '@/features/localData/queries';
import { CompareView } from '@/features/compare/CompareView';
import { OptionsDrawer } from '@/features/variants/OptionsDrawer';
import { useOptions } from '@/features/variants/options';
import {
  baselineName,
  baselineRules,
  beyondRulesText,
  breaksRulesText,
  isExplore,
  notCheckedNeeds,
  notCheckedText,
  splitReport,
  uncheckedRules,
} from '@/features/violations/group';
import { ViolationsDrawer } from '@/features/violations/ViolationsDrawer';
import { BriefGapDrawer, BriefGapLine, BriefGapList } from '@/features/briefGap/BriefGap';
import { useBriefGap } from '@/features/briefGap/queries';

/** The quiet follow-up after undoing an edit the language model read. */
const UNDO_FOLLOW_UP = 'Not what you meant? Tell me more.';

const errorText = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.problem.message : fallback;

/**
 * Step 4 — Refine. Default (budget 7 + chrome): full-bleed 3D model, chat edit box, collapsed
 * headline pill, 3-number summary, Undo, "Options", primary "Export". Selecting a building opens
 * a mini-menu. Only when the design breaks a rule, the summary's "Breaks N rules" opens the
 * broken rules grouped by clause (one click, RFC-0006). When the design falls short of the brief,
 * one quiet line under the summary says what and why, with "What you asked for" one click away
 * (inside the broken-rules drawer when that control is shown). "Options" (one click) is the variant
 * gallery and, before any options exist, the place to make them (US4); from it, 2–3 options open
 * side by side in Compare.
 *
 * Chat edits with several valid meanings ("less dense") come back as a question with 2–4
 * options: a transient choice list appears above the chat box (arrow keys, Enter, Escape) with
 * "Something else…" to answer in your own words; picking applies the option's pre-validated
 * values. Undoing an edit the language model read adds one quiet "Tell me more" to the status
 * line; typing continues with that context. With no question pending the view is unchanged.
 *
 * When the design carries massing previews (RFC-0019), a quiet "Massing preview" radio group over
 * the model (one control) shows the same built-up area "As designed", at "Max height" or at
 * "Max footprint", with one line of heights and coverage. It is a view toggle: nothing is sent,
 * and a new design starts "As designed" again.
 * RFC-0018 Explore mode (the design's own mode, never the project's current one): the code is
 * reported, not applied. With no broken limit, the strip names the code and either "Within it" or
 * "Beyond it on N rules" (one click: the deltas, in the broken-rules drawer's place).
 */
export function RefineStep({ projectId }: StepProps) {
  const journey = useJourney(projectId);
  const ctx = journey?.context;
  const units = usePreferences((s) => s.units);
  const modelRef = useRef<HTMLDivElement>(null);
  const pillPanelId = useId();
  const statusId = useId();

  const [selection, setSelection] = useState<{
    id: string;
    point: { x: number; y: number } | null;
  } | null>(null);
  const [whyFor, setWhyFor] = useState<string | null>(null);
  const [chat, setChat] = useState('');
  const [busyLabel, setBusyLabel] = useState<string | null>(null);
  const [status, setStatus] = useState('');
  /** What the last chat edit couldn't do yet (a second quiet line). */
  const [cantDo, setCantDo] = useState('');
  /** The clarifying question the last chat edit asked, with the request it asked about. */
  const [question, setQuestion] = useState<EditFollowUp | null>(null);
  /** The options offered with the question (a transient choice list above the chat box). */
  const [choices, setChoices] = useState<EditOption[]>([]);
  /** The last applied chat edit (Undo reports it and may ask for more). */
  const [lastEdit, setLastEdit] = useState<{
    turnId: string;
    request: string;
    interpreted: boolean;
    intentId: string;
  } | null>(null);
  /** After undoing a language-model edit: "Not what you meant? Tell me more." */
  const [followUpLine, setFollowUpLine] = useState('');
  const chatRef = useRef<HTMLInputElement>(null);
  const [error, setError] = useState<string | null>(null);
  const [pillOpen, setPillOpen] = useDisclosure('refine.headline');
  const dataStatus = useDataStatus(projectId);
  const optionsState = useOptions(projectId);
  const [optionsOpen, setOptionsOpen] = useState(false);
  const [selectedOptions, setSelectedOptions] = useState<string[]>([]);
  const [comparing, setComparing] = useState<OptionSummary[] | null>(null);
  const [promoting, setPromoting] = useState<string | null>(null);
  const [optionError, setOptionError] = useState<string | null>(null);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [baselineOpen, setBaselineOpen] = useState(false);
  const [gapOpen, setGapOpen] = useState(false);
  const gap = useBriefGap(ctx?.variant?.id ?? '');
  /** Massing preview (RFC-0018): a view toggle for one design; a new design starts "As designed". */
  const [preview, setPreview] = useState<{ variantId: string; key: PreviewKey } | null>(null);
  const current = ctx?.variant ?? null;
  const previewKey: PreviewKey =
    current?.previews && preview?.variantId === current.id ? preview.key : 'as_designed';
  const shown = useMemo(
    () => (current ? variantForPreview(current, previewKey) : null),
    [current, previewKey],
  );

  const closeMenu = useCallback(() => {
    setSelection((s) => (s ? { id: s.id, point: null } : s));
    modelRef.current?.querySelector<HTMLElement>('.model-view')?.focus();
  }, []);

  if (!ctx?.variant || !ctx.intent || !shown) return null;
  const { variant, intent } = ctx;
  const busy = busyLabel !== null;

  /**
   * Apply an intent edit, then regenerate only what changed. A chat edit may come back as a
   * clarifying question (shown in the status line; the next message answers it) or as "nothing
   * could change" (the reason, and what can't be done yet, as quiet lines).
   */
  const change = async (edit: Parameters<typeof api.editIntent>[1], request?: string) => {
    setError(null);
    setCantDo('');
    setFollowUpLine('');
    setBusyLabel('choice' in edit ? 'Applying your choice…' : 'Understanding your change…');
    try {
      const result = await api.editIntent(intent.id, edit);
      if (isEditReply(result)) {
        if (result.question && 'text' in edit) {
          setQuestion({
            request: edit.follow_up?.request ?? edit.text,
            question: result.question,
            ...(result.turn_id ? { turn_id: result.turn_id } : {}),
          });
          setChoices(result.options ?? []);
          setStatus('');
          return true; // the box is cleared for the answer
        }
        setQuestion(null);
        setChoices([]);
        setStatus(
          result.notes?.join(' ') ?? (result.understood ? `Understood: ${result.understood}` : ''),
        );
        setCantDo(result.unsupported ?? '');
        return false;
      }
      const child = result;
      setQuestion(null);
      setChoices([]);
      setLastEdit(
        child.edit_turn && request
          ? {
              turnId: child.edit_turn.id,
              request,
              interpreted: child.edit_turn.interpreted,
              intentId: intent.id,
            }
          : null,
      );
      const { understood, cantDo: notYet } = splitChangeSummary(child.change_summary);
      const said = 'patch' in edit ? understood : understood ? `Understood: ${understood}` : '';
      setCantDo(notYet);
      if (!child.affected_stages?.length) {
        setStatus(said || 'Nothing changed.');
        return false;
      }
      setStatus(said);
      const confirmed: DesignIntent = {
        ...child,
        ...(await api.confirmIntent(child.id)),
        status: 'confirmed',
      };
      setBusyLabel(stageLabel(child.affected_stages[0] ?? 1));
      const next = await runJob({
        projectId,
        intent: confirmed,
        onProgress: (job) => job.progress && setBusyLabel(job.progress.label),
      });
      if (getJourney(projectId)?.step === 'refine') {
        sendJourney(projectId, { type: 'DESIGN_UPDATED', intent: confirmed, variant: next });
      }
      return true;
    } catch (e) {
      setError(errorText(e, "That change didn't apply. Your design is unchanged — try again."));
      return false;
    } finally {
      setBusyLabel(null);
    }
  };

  const onChat = async (event: FormEvent) => {
    event.preventDefault();
    const text = chat.trim();
    if (!text || busy) return;
    const request = question?.request ?? text;
    if (await change(question ? { text, follow_up: question } : { text }, request)) setChat('');
  };

  /** Pick one of the offered options: its pre-validated values apply (no second reading). */
  const choose = (option: EditOption) => {
    if (!question?.turn_id || busy) return;
    void change({ choice: { turn_id: question.turn_id, option_id: option.id } }, question.request);
  };

  /** Set the pending question aside: the next message is a fresh request. */
  const dismissQuestion = () => {
    setQuestion(null);
    setChoices([]);
    setFollowUpLine('');
    chatRef.current?.focus();
  };

  const undo = () => {
    sendJourney(projectId, { type: 'UNDO' });
    setChoices([]);
    setCantDo('');
    const undone = lastEdit;
    setLastEdit(null);
    if (undone) {
      // the version before the edit is current again; a language-model edit asks for more
      void api.editFeedback(undone.turnId, { outcome: 'undone' }).catch(() => undefined);
    }
    if (undone?.interpreted) {
      setQuestion({
        request: undone.request,
        question: UNDO_FOLLOW_UP,
        turn_id: undone.turnId,
      });
      setFollowUpLine(UNDO_FOLLOW_UP);
      setStatus('Undone.');
    } else {
      setQuestion(null);
      setStatus('Undone.');
    }
  };

  /** Make an option the working design (Undo returns to the previous one). */
  const applyOption = async (option: OptionSummary) => {
    setOptionError(null);
    setPromoting(option.variant_id);
    try {
      const result = await api.promoteVariant(option.variant_id, intent.id);
      if (getJourney(projectId)?.step === 'refine') {
        sendJourney(projectId, {
          type: 'DESIGN_UPDATED',
          intent: result.intent,
          variant: result.variant,
        });
      }
      setComparing(null);
      setOptionsOpen(false);
      setSelectedOptions([]);
      setStatus(`Now working on ${option.label}.`);
    } catch (e) {
      setOptionError(errorText(e, "That option wasn't applied. Your design is unchanged."));
    } finally {
      setPromoting(null);
    }
  };

  const optionCount = optionsState?.options.length ?? 0;

  const onHeadline = (key: HeadlineKey, value: string) => {
    void change({ patch: [{ op: 'replace', path: `/headline/${key}/value`, value }] });
  };

  const selectedIndex = selection ? shown.buildings.findIndex((b) => b.id === selection.id) : -1;
  const selected = selectedIndex >= 0 ? shown.buildings[selectedIndex] : undefined;
  const selectedLabel = !selected
    ? ''
    : selected.structure === 'podium'
      ? `Building ${selectedIndex + 1} · parking podium`
      : `Building ${selectedIndex + 1} · ${selected.floors} floors${selected.base_m ? ' on a parking podium' : ''}, ${selected.use === 'mixed' ? 'shops below homes' : selected.use}`;
  const isLocked = selection ? ctx.locked.includes(selection.id) : false;
  // RFC-0015: a rule that could not be checked is never shown as broken
  const { broken: violations } = splitReport(variant.constraint_report);
  const unchecked = uncheckedRules(variant.constraint_report);
  // RFC-0018: labels follow the design's own mode (switching the project never relabels it)
  const baseline = isExplore(variant) ? (variant.constraint_report.baseline ?? null) : null;
  const beyond = baselineRules(baseline);
  const codeName = baselineName(baseline);
  // The brief-gap list moves into whichever rules drawer is shown (no extra control)
  const rulesControl = violations.length > 0 || beyond.length > 0;

  return (
    <main
      className="surface surface--refine"
      data-surface=""
      data-step="refine"
      aria-labelledby="refine-title"
    >
      <h1 id="refine-title" className="visually-hidden">
        Refine your district
      </h1>
      <div className="refine__model" ref={modelRef}>
        <ModelView
          variant={shown}
          boundary={ctx.site?.boundary ?? null}
          surroundings={ctx.site?.context ?? null}
          interactive
          selectedId={selection?.id ?? null}
          lockedIds={ctx.locked}
          onSelect={(id, point) => setSelection(id ? { id, point: point ?? null } : null)}
        />
        {selection?.point && selected ? (
          <BuildingMenu
            title={selectedLabel}
            point={selection.point}
            onClose={closeMenu}
            actions={[
              {
                id: 'why',
                label: 'Why?',
                onSelect: () => {
                  setWhyFor(selection.id);
                  setSelection({ id: selection.id, point: null });
                },
              },
              {
                id: 'lock',
                label: isLocked ? 'Unlock' : 'Lock',
                onSelect: () => {
                  sendJourney(projectId, { type: 'TOGGLE_LOCK', elementId: selection.id });
                  setStatus(
                    isLocked ? 'Building unlocked.' : 'Building locked — it will stay as it is.',
                  );
                  closeMenu();
                },
              },
            ]}
          />
        ) : null}
        {variant.previews ? (
          <div className="refine__preview">
            <SegmentedControl
              label="Massing preview"
              value={previewKey}
              options={PREVIEW_OPTIONS}
              onChange={(key) => setPreview({ variantId: variant.id, key })}
            />
            <p className="refine__preview-note" aria-live="polite">
              {previewCaption(variant, previewKey, units)}
            </p>
          </div>
        ) : null}
      </div>

      <div className="refine__top">
        <div className="refine__summary">
          <dl className="summary-strip" aria-label="Design summary">
            {summaryNumbers(shown, units).map((n) => (
              <div key={n.label} className="summary-strip__item">
                <dt>{n.label}</dt>
                <dd>{n.value}</dd>
              </div>
            ))}
            {provisionalOf(dataStatus.data) ? (
              <div className="summary-strip__item summary-strip__item--note">
                <dt>Local data</dt>
                <dd>Provisional</dd>
              </div>
            ) : null}
            {violations.length > 0 ? (
              <div className="summary-strip__item summary-strip__item--warning">
                <dt>Rules</dt>
                <dd>
                  <button
                    type="button"
                    className="summary-strip__rules"
                    aria-haspopup="dialog"
                    onClick={() => setRulesOpen(true)}
                  >
                    {breaksRulesText(violations.length)}
                  </button>
                </dd>
              </div>
            ) : beyond.length > 0 ? (
              <div
                className="summary-strip__item summary-strip__item--note"
                title={`Explore mode: ${codeName} is reported, not applied.`}
              >
                <dt>{codeName}</dt>
                <dd>
                  <button
                    type="button"
                    className="summary-strip__rules"
                    aria-haspopup="dialog"
                    aria-label={`${codeName}: ${beyondRulesText(beyond.length)}`}
                    onClick={() => setBaselineOpen(true)}
                  >
                    {beyondRulesText(beyond.length)}
                  </button>
                </dd>
              </div>
            ) : baseline ? (
              <div
                className="summary-strip__item summary-strip__item--note"
                title={
                  unchecked.length > 0
                    ? `Explore mode: reported against ${codeName}. ${notCheckedText(unchecked)}: they need ${notCheckedNeeds(unchecked)}.`
                    : `Explore mode: reported against ${codeName}, not applied.`
                }
              >
                <dt>Rules</dt>
                <dd>
                  {unchecked.length > 0
                    ? `Within ${codeName} · ${notCheckedText(unchecked)}`
                    : `Within ${codeName}`}
                </dd>
              </div>
            ) : unchecked.length > 0 ? (
              <div
                className="summary-strip__item summary-strip__item--note"
                title={`These rules need ${notCheckedNeeds(unchecked)}: set it in the site rules to check them.`}
              >
                <dt>Rules</dt>
                <dd>{notCheckedText(unchecked)}</dd>
              </div>
            ) : null}
          </dl>
          {gap.data ? (
            <BriefGapLine
              gap={gap.data}
              showDetails={!rulesControl}
              onDetails={() => setGapOpen(true)}
            />
          ) : null}
        </div>

        <div className="headline-pill">
          <button
            type="button"
            className="headline-pill__trigger"
            aria-expanded={pillOpen}
            aria-controls={pillPanelId}
            onClick={() => setPillOpen(!pillOpen)}
          >
            {headlineSentence(intent)}
            <span className="ds-disclosure__chevron" aria-hidden="true" />
          </button>
          <div id={pillPanelId} className="headline-pill__panel" hidden={!pillOpen}>
            {pillOpen ? (
              <HeadlineControls intent={intent} onChange={onHeadline} disabled={busy} />
            ) : null}
          </div>
        </div>
      </div>

      <div className="refine__bottom">
        <form className="chat" onSubmit={onChat}>
          {error ? <ErrorNotice title="Change not applied." message={error} /> : null}
          <p id={statusId} className="chat__status" role="status" aria-live="polite">
            {busyLabel ??
              (followUpLine ? (
                <>
                  {status} Not what you meant?{' '}
                  <button
                    type="button"
                    className="chat__link"
                    onClick={() => chatRef.current?.focus()}
                  >
                    Tell me more
                  </button>
                </>
              ) : (
                (question?.question ?? status)
              ))}
          </p>
          {cantDo && !busy ? (
            <p className="chat__status chat__status--note">Can&apos;t do yet: {cantDo}</p>
          ) : null}
          {choices.length && question && !followUpLine ? (
            <EditChoices
              key={question.turn_id ?? question.question}
              labelledBy={statusId}
              options={choices}
              disabled={busy}
              onChoose={choose}
              onSomethingElse={() => chatRef.current?.focus()}
              onDismiss={dismissQuestion}
            />
          ) : null}
          <div className="chat__row">
            <label htmlFor="chat-input" className="visually-hidden">
              Tell me what to change
            </label>
            <input
              ref={chatRef}
              id="chat-input"
              className="chat__input"
              placeholder={
                followUpLine ? 'Tell me more' : question ? 'Your answer' : 'Tell me what to change'
              }
              aria-describedby={question ? statusId : undefined}
              data-slash-focus=""
              value={chat}
              onChange={(e) => setChat(e.target.value)}
              onKeyDown={(e) => {
                // Escape sets the question aside: the next message is a fresh request
                if (e.key === 'Escape' && question) dismissQuestion();
              }}
              autoComplete="off"
              enterKeyHint="send"
            />
            {/* Part of the chat box (one control): Enter sends, so the arrow is for pointers only. */}
            <button
              type="submit"
              className="chat__send"
              tabIndex={-1}
              aria-label="Apply change"
              aria-disabled={busy || !chat.trim() || undefined}
            >
              {busy ? (
                <span className="ds-spinner" aria-hidden="true" />
              ) : (
                <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
                  <path
                    d="M3 9h11M10 4.5L14.5 9 10 13.5"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.8"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                </svg>
              )}
            </button>
          </div>
        </form>

        <div className="refine__actions">
          <Button
            variant="secondary"
            aria-haspopup="dialog"
            aria-label={optionCount ? `Options, ${optionCount} ready` : 'Options'}
            onClick={() => {
              setOptionError(null);
              setOptionsOpen(true);
            }}
          >
            Options
            {optionsState?.status === 'running' ? (
              <span className="ds-spinner" aria-hidden="true" />
            ) : optionCount ? (
              <span className="refine__options-count" aria-hidden="true">
                {optionCount}
              </span>
            ) : null}
          </Button>
          <Button variant="secondary" disabled={ctx.history.length === 0 || busy} onClick={undo}>
            Undo
          </Button>
          <PrimaryButton disabled={busy} onClick={() => sendJourney(projectId, { type: 'EXPORT' })}>
            Export
          </PrimaryButton>
        </div>
      </div>

      <OptionsDrawer
        open={optionsOpen}
        onOpenChange={setOptionsOpen}
        projectId={projectId}
        intent={intent}
        currentVariantId={variant.id}
        boundary={ctx.site?.boundary ?? null}
        selected={selectedOptions}
        onSelectedChange={setSelectedOptions}
        onCompare={(options) => {
          setOptionError(null);
          setOptionsOpen(false);
          setComparing(options);
        }}
        onUse={(option) => void applyOption(option)}
        busyId={promoting}
        error={optionError}
      />
      <CompareView
        open={comparing !== null}
        onOpenChange={(open) => {
          if (open) return;
          setComparing(null);
          setOptionsOpen(true); // back to the gallery, selection kept
        }}
        options={comparing ?? []}
        boundary={ctx.site?.boundary ?? null}
        surroundings={ctx.site?.context ?? null}
        currentVariantId={variant.id}
        onUse={(option) => void applyOption(option)}
        busyId={promoting}
        error={optionError}
      />
      <ViolationsDrawer
        open={rulesOpen && violations.length > 0}
        onOpenChange={setRulesOpen}
        violations={violations}
      >
        {gap.data?.headline ? (
          <section className="brief-gap__section" aria-label="What you asked for">
            <h3>What you asked for</h3>
            <BriefGapList gap={gap.data} />
          </section>
        ) : null}
      </ViolationsDrawer>
      <ViolationsDrawer
        open={baselineOpen && violations.length === 0 && beyond.length > 0}
        onOpenChange={setBaselineOpen}
        violations={beyond}
        title={`Where this design goes beyond ${codeName}`}
        description={`Explore mode: ${codeName} is not applied. These are the deltas against it. Switch to Comply mode in the building rules to design within it.`}
      >
        {gap.data?.headline ? (
          <section className="brief-gap__section" aria-label="What you asked for">
            <h3>What you asked for</h3>
            <BriefGapList gap={gap.data} />
          </section>
        ) : null}
      </ViolationsDrawer>
      {gap.data?.headline ? (
        <BriefGapDrawer open={gapOpen && !rulesControl} onOpenChange={setGapOpen} gap={gap.data} />
      ) : null}
      <WhyDrawer
        open={whyFor !== null}
        onOpenChange={(open) => !open && setWhyFor(null)}
        variantId={variant.id}
        elementId={whyFor}
        elementLabel={selectedLabel || 'Selected building'}
        intent={intent}
      />
    </main>
  );
}
