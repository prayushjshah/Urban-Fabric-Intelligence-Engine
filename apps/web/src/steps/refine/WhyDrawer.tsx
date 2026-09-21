import { useQuery } from '@tanstack/react-query';
import type { DesignIntent } from '@pingala/schema';
import { api, ApiError } from '@/api';
import { Drawer, ErrorNotice } from '@/design-system/components';
import { CODE_PACK_NAMES } from '../shared/labels';

/** Where measured data came from (RFC-0014 ``data_ref.level``). */
const DATA_LEVEL: Record<string, string> = {
  local: 'Measured in the site’s own city.',
  region: 'Measured in places of the same region or climate.',
  global: 'Measured across all our places.',
};

/**
 * "Why?" drawer (one click): the rule applied, its rationale and where it comes from —
 * precedent places with their weights, measured data, a code clause, or the designer's own limit.
 */
export function WhyDrawer({
  open,
  onOpenChange,
  variantId,
  elementId,
  elementLabel,
  intent,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  variantId: string;
  elementId: string | null;
  elementLabel: string;
  intent: DesignIntent | null;
}) {
  const explanation = useQuery({
    queryKey: ['explain', variantId, elementId],
    queryFn: () => api.explain(variantId, elementId ? { element: elementId } : {}),
    enabled: open && elementId !== null,
  });

  const nameFor = (sampleId: string) =>
    intent?.precedents.find((p) => p.sample_id === sampleId)?.name ?? 'A library place';

  const data = explanation.data;
  const provenance = data?.provenance;

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title="Why it looks like this"
      description={elementLabel}
    >
      {explanation.isPending ? (
        <p className="muted" role="status">
          Finding the rule…
        </p>
      ) : explanation.isError ? (
        <ErrorNotice
          title="We couldn't load the explanation."
          message={
            explanation.error instanceof ApiError
              ? explanation.error.problem.message
              : 'Close this panel and try again.'
          }
        />
      ) : data && provenance ? (
        <div className="why">
          <section>
            <h3 className="why__heading">The rule</h3>
            <p className="why__statement">{data.statement}</p>
          </section>
          <section>
            <h3 className="why__heading">Why</h3>
            <p>{data.rationale}</p>
          </section>
          <section>
            <h3 className="why__heading">Based on</h3>
            {(provenance.source === 'precedent' || provenance.source === 'data') &&
            provenance.precedent_refs?.length ? (
              <ul className="why__sources">
                {provenance.precedent_refs.map((ref) => (
                  <li key={ref.sample_id} className="why__source">
                    <span className="why__source-name">{nameFor(ref.sample_id)}</span>
                    <span className="why__weight" aria-hidden="true">
                      <span style={{ width: `${Math.round(ref.weight * 100)}%` }} />
                    </span>
                    <span className="why__percent">{Math.round(ref.weight * 100)}%</span>
                  </li>
                ))}
              </ul>
            ) : provenance.source === 'code' && provenance.code_ref ? (
              <p>
                {CODE_PACK_NAMES[provenance.code_ref.pack] ?? 'Local code'},{' '}
                {provenance.code_ref.clause}
              </p>
            ) : provenance.source === 'data' ? (
              <p>{DATA_LEVEL[provenance.data_ref?.level ?? 'global']}</p>
            ) : provenance.source === 'user' ? (
              <p>A limit or change you set.</p>
            ) : (
              <p>A sensible default for this kind of place.</p>
            )}
            {provenance.note ? <p className="muted">{provenance.note}</p> : null}
          </section>
        </div>
      ) : null}
    </Drawer>
  );
}
