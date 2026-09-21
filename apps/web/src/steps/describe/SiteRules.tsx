import { useQuery } from '@tanstack/react-query';
import { useId, useState } from 'react';
import type { CodeInputSpec, CodeInputValue, DesignMode, SiteContext } from '@/api';
import { useProjectMode } from '@/app/queries';
import { Disclosure } from '@/design-system/components';
import {
  CODE_PACK_SHORT,
  effectiveInputs,
  effectivePack,
  effectiveZone,
  inputHint,
  inputLabel,
  inputsNeededForLimits,
  MAX_HEADLINE_INPUTS,
  openQuestions,
  packChipLabel,
  siteRulesStore,
  uncheckedSummary,
  useSiteRules,
  valueLabel,
} from '@/journey/siteRules';
import { NoStatutoryRules } from '../shared/NoStatutoryRules';
import { notCovered } from '../shared/noRules';
import { codeCheckQuery, codePacksQuery, suggestionsQuery } from './siteRulesQueries';

function InputControl({
  spec,
  value,
  onChange,
}: {
  spec: CodeInputSpec;
  value: CodeInputValue | undefined;
  onChange: (value: CodeInputValue | undefined) => void;
}) {
  const id = useId();
  const hint = inputHint(spec);
  const label = inputLabel(spec);
  let control;
  if (spec.enum?.length) {
    control = (
      <select
        id={id}
        className="ds-input"
        value={typeof value === 'string' ? value : ''}
        aria-describedby={`${id}-hint`}
        onChange={(e) => onChange(e.target.value || undefined)}
      >
        <option value="">Not sure yet</option>
        {spec.enum.map((option) => (
          <option key={option} value={option}>
            {valueLabel(spec, option)}
          </option>
        ))}
      </select>
    );
  } else if (spec.type === 'boolean') {
    control = (
      <select
        id={id}
        className="ds-input"
        value={value === undefined ? '' : value ? 'yes' : 'no'}
        aria-describedby={`${id}-hint`}
        onChange={(e) => onChange(e.target.value === '' ? undefined : e.target.value === 'yes')}
      >
        <option value="">Not sure yet</option>
        <option value="yes">Yes</option>
        <option value="no">No</option>
      </select>
    );
  } else {
    control = (
      <input
        id={id}
        className="ds-input"
        type="number"
        inputMode="decimal"
        min={0}
        value={typeof value === 'number' ? value : ''}
        aria-describedby={`${id}-hint`}
        onChange={(e) => {
          const n = e.target.valueAsNumber;
          onChange(Number.isFinite(n) && n > 0 ? n : undefined);
        }}
      />
    );
  }
  return (
    <div className="ds-input-field">
      <label htmlFor={id}>{label}</label>
      {control}
      <span id={`${id}-hint`} className="site-rules__hint">
        {hint}
      </span>
    </div>
  );
}

const MODE_NAMES: Record<DesignMode, string> = {
  explore: 'Explore mode',
  comply: 'Comply mode',
};

const MODE_CHOICES: { value: DesignMode; label: string }[] = [
  { value: 'explore', label: 'Explore mode: report against the rules (no cap)' },
  { value: 'comply', label: 'Comply mode: the rules bind' },
];

/**
 * RFC-0018: how the rules apply to the project's new designs, inside the chip's panel (one click,
 * no default-view control). Designs already made keep their own mode.
 */
function ModeControl({ projectId }: { projectId: string }) {
  const id = useId();
  const { mode, setMode, pending, failed } = useProjectMode(projectId);
  if (!mode) return null;
  return (
    <div className="ds-input-field site-rules__mode">
      <label htmlFor={id}>How the rules apply</label>
      <select
        id={id}
        className="ds-input"
        value={mode}
        disabled={pending}
        aria-describedby={`${id}-hint`}
        onChange={(e) => setMode(e.target.value as DesignMode)}
      >
        {MODE_CHOICES.map((choice) => (
          <option key={choice.value} value={choice.value}>
            {choice.label}
          </option>
        ))}
      </select>
      <span id={`${id}-hint`} className="site-rules__hint" role={failed ? 'alert' : undefined}>
        {failed
          ? "The change wasn't saved. Try again."
          : mode === 'explore'
            ? 'The rules are not applied: every design is reported against them, with the difference. Your own limits and safety floors still apply. Designs already made keep their own mode.'
            : 'Designs stay within the rules; one that breaks a rule says so. Designs already made keep their own mode.'}
      </span>
    </div>
  );
}

/**
 * The site's building rules, placed quietly under the site preview (ui-disclosure.md, Step 1:
 * code pack auto-suggested from the location, shown as a chip once the site is known).
 *
 * - Default: one chip, e.g. "Mumbai DCPR 2034 · Suburbs · change".
 * - One click (chip): choose other rules or another part of the city.
 * - One click ("Site details"): at most 3 missing code inputs; the rest behind "More details".
 * - RFC-0018: the chip ends with the project's mode ("· Explore mode" / "· Comply mode"); the
 *   switch is in the chip's panel ("How the rules apply").
 */
export function SiteRules({ projectId, site }: { projectId: string; site: SiteContext }) {
  const [changing, setChanging] = useState(false);
  const panelId = useId();
  const choice = useSiteRules(projectId, site.id);
  const suggestions = useQuery(suggestionsQuery(site.id));
  const pack = effectivePack(choice, suggestions.data);
  const inputs = effectiveInputs(choice, suggestions.data, pack);
  const packs = useQuery({ ...codePacksQuery(), enabled: changing });
  const { mode } = useProjectMode(projectId);
  const modeName = mode ? MODE_NAMES[mode] : null;
  const check = useQuery({
    // Asked without the designer's answers, so the questions stay put while they are answered.
    ...codeCheckQuery(site.id, pack ? { code_pack: pack } : {}, site.status),
    enabled: pack !== null && pack !== 'generic',
  });

  if (suggestions.isPending) {
    return (
      <p className="site-rules__status muted" role="status">
        Finding the local building rules…
      </p>
    );
  }
  if (suggestions.isError || pack === null) {
    return (
      <p className="site-rules__status muted" role="status">
        We couldn't look up local building rules. Your own limits still apply.
      </p>
    );
  }

  // No statutory rules for this location: say so plainly. Generic limits still apply, and no other
  // code can be picked for a place it doesn't govern.
  if (notCovered(suggestions.data.jurisdiction) && choice.codePack === null) {
    return <NoStatutoryRules siteId={site.id} className="site-rules" />;
  }

  const areaType = typeof inputs.area_type === 'string' ? inputs.area_type : undefined;
  const zone = pack === 'generic' ? null : effectiveZone(choice, suggestions.data, pack);
  const suggested = effectiveInputs({ ...choice, inputs: {} }, suggestions.data, pack);
  if (zone && zone.source !== 'user') suggested.zone = zone.value; // asked in the chip, not below
  const questions = pack === 'generic' ? [] : openQuestions(check.data, suggested);
  const unanswered = questions.some((q) => inputs[q.name] === undefined);
  const neededForLimits = inputsNeededForLimits(check.data);
  const limitsWaiting = questions.some(
    (q) => inputs[q.name] === undefined && neededForLimits.has(q.name),
  );
  const headline = questions.slice(0, MAX_HEADLINE_INPUTS);
  const more = questions.slice(MAX_HEADLINE_INPUTS);
  const setInput = (name: string, value: CodeInputValue | undefined) =>
    siteRulesStore.getState().setInput(projectId, site.id, name, value);
  const packInfo = packs.data?.find((p) => p.id === pack);
  const areaSpec = packInfo?.inputs.find((i) => i.name === 'area_type');
  const zoneSpec = zone ? packInfo?.inputs.find((i) => i.name === 'zone') : undefined;
  const chipLabel = packChipLabel(
    pack,
    areaType,
    zone ? (zoneSpec ? valueLabel(zoneSpec, zone.value) : zone.value) : undefined,
  );

  return (
    <div className="site-rules">
      <button
        type="button"
        className="ds-chip ds-chip--accent site-rules__chip"
        aria-expanded={changing}
        aria-controls={panelId}
        aria-label={`Building rules: ${chipLabel}${modeName ? ` · ${modeName}` : ''}. Change`}
        onClick={() => setChanging(!changing)}
      >
        {chipLabel}
        {modeName ? ` · ${modeName}` : null}
        <span className="site-rules__change" aria-hidden="true">
          · change
        </span>
      </button>

      <div id={panelId} className="site-rules__panel" hidden={!changing}>
        {changing ? (
          <>
            <p className="site-rules__hint">{suggestions.data.message}</p>
            <ModeControl projectId={projectId} />
            {packs.data ? (
              <div className="field-row">
                <label className="ds-input-field">
                  <span>Building rules</span>
                  <select
                    className="ds-input"
                    value={pack}
                    onChange={(e) =>
                      siteRulesStore.getState().setPack(projectId, site.id, e.target.value)
                    }
                  >
                    {packs.data.map((p) => (
                      <option key={p.id} value={p.id}>
                        {CODE_PACK_SHORT[p.id] ?? p.title}
                      </option>
                    ))}
                  </select>
                </label>
                {areaSpec ? (
                  <InputControl
                    spec={areaSpec}
                    value={inputs.area_type}
                    onChange={(value) => setInput('area_type', value)}
                  />
                ) : null}
                {zoneSpec && zone ? (
                  <InputControl
                    spec={zoneSpec}
                    value={zone.value}
                    onChange={(value) => setInput('zone', value)}
                  />
                ) : null}
                {zone?.reason ? <p className="site-rules__hint">{zone.reason}</p> : null}
              </div>
            ) : (
              <p className="muted" role="status">
                {packs.isError ? "The list of rules couldn't be loaded." : 'Loading the rules…'}
              </p>
            )}
          </>
        ) : null}
      </div>

      {headline.length ? (
        <Disclosure
          id="describe.site-details"
          label={
            limitsWaiting
              ? `Site details · needed for ${uncheckedSummary(check.data) ?? 'key limits'}`
              : unanswered
                ? 'Site details · optional'
                : 'Site details'
          }
          expandedLabel="Site details"
          className="site-rules__details"
        >
          <p className="site-rules__hint">
            Answer what you know. Rules that need a missing detail are listed as not checked.
          </p>
          <div className="field-row">
            {headline.map((spec) => (
              <InputControl
                key={spec.name}
                spec={spec}
                value={inputs[spec.name]}
                onChange={(value) => setInput(spec.name, value)}
              />
            ))}
          </div>
          {more.length ? (
            <Disclosure id="describe.site-details.more" label="More details">
              <div className="field-row">
                {more.map((spec) => (
                  <InputControl
                    key={spec.name}
                    spec={spec}
                    value={inputs[spec.name]}
                    onChange={(value) => setInput(spec.name, value)}
                  />
                ))}
              </div>
            </Disclosure>
          ) : null}
        </Disclosure>
      ) : null}
    </div>
  );
}
