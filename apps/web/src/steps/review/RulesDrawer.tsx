import { useQuery } from '@tanstack/react-query';
import type { DesignIntent, SiteContext } from '@/api';
import { Drawer } from '@/design-system/components';
import {
  CODE_PACK_SHORT,
  inputLabel,
  LIMIT_NAMES,
  packChipLabel,
  siteWaitingLimits,
} from '@/journey/siteRules';
import { codeCheckQuery } from '../describe/siteRulesQueries';

type Constraint = SiteContext['hard_constraints'][number];

const sentenceCase = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

const KIND_LABELS: Record<Constraint['kind'], string> = {
  fsi_max: 'Built intensity (FSI) at most',
  coverage_max: 'Ground coverage at most',
  height_max: 'Building height at most',
  setback_front: 'Front setback at least',
  setback_side: 'Side setback at least',
  setback_rear: 'Rear setback at least',
  road_width_min: 'Road width at least',
  parking_min: 'Parking at least',
  use_restriction: 'Use restriction',
  open_space_min: 'Open space at least',
};

const nf = new Intl.NumberFormat('en', { maximumFractionDigits: 2 });

function constraintValue(c: Constraint): string {
  switch (c.unit) {
    case 'share':
      return `${nf.format(c.value * 100)}%`;
    case 'm':
      return `${nf.format(c.value)} m`;
    case 'spaces_per_100m2':
      return `${nf.format(c.value)} spaces per 100 m²`;
    default:
      return c.kind === 'open_space_min' || c.kind === 'coverage_max'
        ? `${nf.format(c.value * 100)}%`
        : nf.format(c.value);
  }
}

function constraintSource(c: Constraint): string {
  const ref = c.provenance.code_ref;
  if (c.provenance.source === 'user') return 'Your limit';
  if (ref) return `${CODE_PACK_SHORT[ref.pack] ?? ref.pack.toUpperCase()}, ${ref.clause}`;
  return 'Local rule';
}

/**
 * "Rules that apply" (one click from Review): clashes with the brief, the limits applied to the
 * site, and advisory rules to check by hand. Advisories and rules that still need review are only
 * shown here, never in a default view (Constitution I, V).
 */
export function RulesDrawer({
  open,
  onOpenChange,
  intent,
  site,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  intent: DesignIntent;
  site: SiteContext | null;
}) {
  const pack = site?.code_pack;
  const check = useQuery({
    ...codeCheckQuery(site?.id ?? '', {}, site?.status ?? ''),
    enabled: !!site && !!pack && pack.id !== 'generic',
  });
  const areaType = pack?.inputs && (pack.inputs as Record<string, unknown>).area_type;
  const description = pack
    ? `${packChipLabel(pack.id, typeof areaType === 'string' ? areaType : undefined)}${pack.zone ? ` · ${pack.zone.replaceAll('_', ' ')}` : ''}`
    : 'How your brief meets the limits on this site';
  const needsReview = new Set(check.data?.needs_review ?? []);
  const siteWaiting = siteWaitingLimits(check.data);
  const designWaiting = (check.data?.unchecked_limits ?? []).filter(
    (u) => u.waiting_for === 'design',
  );
  const limits = site?.hard_constraints ?? [];

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title="Rules that apply"
      description={description}
    >
      <div className="rules">
        {intent.conflicts.length ? (
          <section>
            <h3 className="why__heading">Clashes with your brief</h3>
            <ul className="conflict-list">
              {intent.conflicts.map((c) => (
                <li key={c.id} className="conflict">
                  <p>{c.message}</p>
                  <p className="conflict__resolution">
                    {c.resolution === 'auto_resolved_by_constraint'
                      ? 'The local rule wins.'
                      : (c.options?.map((o) => o.label).join(' or ') ??
                        'Choose how to resolve this.')}
                  </p>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {siteWaiting.length ? (
          <section>
            <h3 className="why__heading">Needs site details</h3>
            <ul className="rules__list">
              {siteWaiting.map((u) => (
                <li key={u.rule_id} className="rules__item rules__item--unchecked">
                  <p>
                    The {LIMIT_NAMES[u.kind] ?? u.kind.replaceAll('_', ' ')} limit needs:{' '}
                    {u.needs
                      .map((name) => {
                        const spec = check.data?.missing_inputs.find((m) => m.name === name);
                        return spec ? inputLabel(spec).toLowerCase() : name.replaceAll('_', ' ');
                      })
                      .join(', ')}
                    .
                  </p>
                  <p className="rules__clause">{u.clause}</p>
                </li>
              ))}
            </ul>
            <p className="rules__missing">
              Add these under Site details in the first step. Until then, the design is not held to
              these limits.
            </p>
          </section>
        ) : null}

        {designWaiting.length ? (
          <section>
            <h3 className="why__heading">Depends on the design</h3>
            <p className="rules__missing">
              {sentenceCase(
                [...new Set(designWaiting.map((u) => LIMIT_NAMES[u.kind] ?? u.kind))].join(', '),
              )}{' '}
              depend on building heights, uses and flat sizes. Pingala doesn't check these against
              the generated buildings yet, so check them with a planner.
            </p>
          </section>
        ) : null}

        {limits.length ? (
          <section>
            <h3 className="why__heading">Limits on this site</h3>
            <ul className="rules__list">
              {limits.map((c) => (
                <li key={c.id} className="rules__item">
                  <p>
                    {KIND_LABELS[c.kind]} {c.kind === 'use_restriction' ? '' : constraintValue(c)}
                  </p>
                  <p className="rules__clause">{constraintSource(c)}</p>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {pack && pack.id !== 'generic' ? (
          <section>
            <h3 className="why__heading">Also check</h3>
            {check.isPending ? (
              <p className="muted" role="status">
                Reading the rules…
              </p>
            ) : check.isError ? (
              <p className="muted">
                These rules couldn't be loaded. Close this panel and try again.
              </p>
            ) : check.data ? (
              <>
                {check.data.advisories.length ? (
                  <ul className="rules__list">
                    {check.data.advisories.map((a) => (
                      <li key={a.rule_id} className="rules__item">
                        <p className="rules__clause">{a.clause}</p>
                        <p>{a.message}</p>
                        {needsReview.has(a.rule_id) ? (
                          <p className="rules__review">Machine-read, verify with a planner</p>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted">Nothing else to check by hand.</p>
                )}
                {check.data.missing_inputs.length ? (
                  <p className="rules__missing">
                    Not checked yet, because some site details are missing:{' '}
                    {check.data.missing_inputs
                      .slice(0, 4)
                      .map((m) => inputLabel(m).toLowerCase())
                      .join(', ')}
                    {check.data.missing_inputs.length > 4 ? ' and more' : ''}. Add them under Site
                    details in the first step.
                  </p>
                ) : null}
                <p className="rules__note">
                  These rules were machine-read from the code text. Verify them with a planner
                  before relying on them.
                </p>
              </>
            ) : null}
          </section>
        ) : null}
      </div>
    </Drawer>
  );
}
