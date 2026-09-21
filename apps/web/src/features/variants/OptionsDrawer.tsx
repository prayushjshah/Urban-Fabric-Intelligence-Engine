import { useState } from 'react';
import type { MultiPolygon } from '@pingala/schema';
import type { DesignIntent, OptionSummary, Polygon } from '@/api';
import {
  Button,
  Drawer,
  EmptyState,
  ErrorNotice,
  RovingGroup,
  SegmentedControl,
} from '@/design-system/components';
import { useDisclosure } from '@/state/disclosure';
import { OptionCard } from './OptionCard';
import { OPTION_COUNTS, startOptions, useOptions, type OptionCount } from './options';
import './variants.css';

/** Cards shown before "Show all" (progressive disclosure: the best few first). */
export const TOP_OPTIONS = 3;
export const MAX_COMPARE = 3;

const COUNT_OPTIONS = OPTION_COUNTS.map((n) => ({
  value: String(n) as `${OptionCount}`,
  label: String(n),
}));

function MakeOptions({
  projectId,
  intent,
  again = false,
}: {
  projectId: string;
  intent: DesignIntent;
  again?: boolean;
}) {
  const [count, setCount] = useState<`${OptionCount}`>('20');
  return (
    <div className="options__make">
      <SegmentedControl
        label="How many"
        value={count}
        options={COUNT_OPTIONS}
        onChange={setCount}
      />
      <Button onClick={() => startOptions(projectId, intent, Number(count))}>
        {again ? `Make a new set of ${count}` : `Make ${count} options`}
      </Button>
    </div>
  );
}

/**
 * Options gallery (US4, one click from Refine): scored options, best first. The best three show
 * with a plan thumbnail; "Show all" reveals the rest. Pick 2–3 to compare, or one to use.
 */
export function OptionsDrawer({
  open,
  onOpenChange,
  projectId,
  intent,
  currentVariantId,
  boundary,
  selected,
  onSelectedChange,
  onCompare,
  onUse,
  busyId,
  error,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  projectId: string;
  intent: DesignIntent;
  currentVariantId: string;
  boundary: Polygon | MultiPolygon | null;
  selected: string[];
  onSelectedChange: (ids: string[]) => void;
  onCompare: (options: OptionSummary[]) => void;
  onUse: (option: OptionSummary) => void;
  busyId: string | null;
  error: string | null;
}) {
  const state = useOptions(projectId);
  const [showAll, setShowAll] = useDisclosure('refine.options.all');
  const [note, setNote] = useState('');
  const options = state?.options ?? [];
  const visible = showAll ? options : options.slice(0, TOP_OPTIONS);
  const chosen = selected
    .map((id) => options.find((o) => o.variant_id === id))
    .filter((o): o is OptionSummary => !!o);
  const busy = busyId !== null;
  const running = state?.status === 'running';

  const toggle = (id: string) => {
    if (selected.includes(id)) {
      onSelectedChange(selected.filter((s) => s !== id));
      setNote('');
    } else if (selected.length >= MAX_COMPARE) {
      setNote(`You can compare up to ${MAX_COMPARE} options. Unselect one first.`);
    } else {
      onSelectedChange([...selected, id]);
      setNote('');
    }
  };

  const status = !state
    ? ''
    : state.status === 'failed'
      ? ''
      : running
        ? state.phase === 'improving'
          ? `Improving the options… ${options.length} ready so far.`
          : `Making options… ${options.length} of ${state.requested} ready.`
        : `${options.length} options, best first. Pick 2 or 3 to compare, or one to use.`;
  const stale =
    state &&
    state.intentId !== intent.id &&
    !options.some((o) => o.variant_id === currentVariantId);
  const single = chosen.length === 1 ? chosen[0] : undefined;

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title="Design options"
      description="Scored options for this design. Every option is checked against the site's limits."
      className="ds-drawer--wide"
    >
      {error ? <ErrorNotice title="That option wasn't applied." message={error} /> : null}
      {state?.error ? <ErrorNotice title="Options didn't finish." message={state.error} /> : null}
      {!state ? (
        <EmptyState
          message="You have one design so far. Make a set of options to compare side by side."
          action={<MakeOptions projectId={projectId} intent={intent} />}
        />
      ) : (
        <div className="options">
          <p className="options__status" role="status" aria-live="polite">
            {running ? <span className="ds-spinner" aria-hidden="true" /> : null}
            {status}
          </p>
          {stale ? (
            <p className="options__note muted">These options were made before your last change.</p>
          ) : null}
          {options.length ? (
            <RovingGroup
              role="listbox"
              label="Design options, best first"
              aria-multiselectable="true"
              className="options__list"
            >
              {visible.map((option, index) => (
                <OptionCard
                  key={option.variant_id}
                  option={option}
                  selected={selected.includes(option.variant_id)}
                  current={option.variant_id === currentVariantId}
                  thumbnail={index < TOP_OPTIONS}
                  boundary={boundary}
                  onToggle={() => toggle(option.variant_id)}
                />
              ))}
            </RovingGroup>
          ) : null}
          {options.length > TOP_OPTIONS ? (
            <button
              type="button"
              className="ds-disclosure__trigger options__more"
              aria-expanded={showAll}
              onClick={() => setShowAll(!showAll)}
            >
              <span className="ds-disclosure__chevron" aria-hidden="true" />
              {showAll ? `Show the best ${TOP_OPTIONS}` : `Show all ${options.length}`}
            </button>
          ) : null}
          {(showAll || state.status === 'failed') && !running ? (
            <MakeOptions projectId={projectId} intent={intent} again />
          ) : null}
          <p className="options__hint muted" aria-live="polite">
            {note ||
              (chosen.length === 0
                ? ''
                : chosen.length === 1
                  ? `${chosen[0]?.label} selected.`
                  : `${chosen.length} selected.`)}
          </p>
          <div className="options__actions">
            <Button
              disabled={busy || chosen.length < 2}
              onClick={() => onCompare(chosen)}
              aria-describedby={chosen.length < 2 ? 'options-compare-hint' : undefined}
            >
              {chosen.length >= 2 ? `Compare ${chosen.length}` : 'Compare'}
            </Button>
            <span id="options-compare-hint" className="visually-hidden">
              Pick 2 or 3 options to compare.
            </span>
            <Button
              disabled={busy || !single || single.variant_id === currentVariantId}
              onClick={() => single && onUse(single)}
            >
              {busyId && single?.variant_id === busyId ? (
                <span className="ds-spinner" aria-hidden="true" />
              ) : null}
              Use this option
            </Button>
          </div>
        </div>
      )}
    </Drawer>
  );
}
