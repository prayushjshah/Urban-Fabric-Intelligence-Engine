import { useEffect, useRef, useState } from 'react';
import type { SiteJurisdiction } from '@/api';
import { Button } from '@/design-system/components';

export const NO_RULES_MESSAGE =
  "Statutory guidelines for this location aren't in Pingala yet, so designs aren't checked against local rules.";

export const REQUEST_THANKS =
  "Thanks — noted. We'll let you know when rules for this area are added.";

/** Sites whose designer already asked (this browser session only; nothing is sent yet). */
const REQUESTED = new Set<string>();

/** Whether the site's location is outside every code pack Pingala can check. */
export function notCovered(jurisdiction: SiteJurisdiction | undefined | null): boolean {
  return !!jurisdiction && !jurisdiction.covered;
}

/**
 * The plain "no statutory rules here" line for a site outside every available code pack, with a
 * quiet "Request guidelines for this area".
 *
 * The request is a DUMMY for now (owner decision 2026-09): it only thanks the designer and calls
 * no backend. TODO(guideline-requests): send `api.requestGuidelines({site_id, region,
 * planned_code_pack})` once `POST /v1/guideline-requests` exists (typed stub in api/client.ts).
 */
export function NoStatutoryRules({ siteId, className }: { siteId: string; className?: string }) {
  const [requested, setRequestedState] = useState(() => REQUESTED.has(siteId));
  const setRequested = (value: boolean) => {
    if (value) REQUESTED.add(siteId);
    setRequestedState(value);
  };
  const [justRequested, setJustRequested] = useState(false);
  const thanks = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    // The button goes away: keep keyboard focus on the answer that replaced it.
    if (justRequested) thanks.current?.focus();
  }, [justRequested]);
  return (
    <div className={`no-rules${className ? ` ${className}` : ''}`} data-testid="no-statutory-rules">
      <p className="no-rules__text">{NO_RULES_MESSAGE}</p>
      <p ref={thanks} className="no-rules__thanks" role="status" tabIndex={-1}>
        {requested ? REQUEST_THANKS : ''}
      </p>
      {requested ? null : (
        <Button variant="quiet" size="sm" onClick={() => {
            setRequested(true);
            setJustRequested(true);
          }}>
          Request guidelines for this area
        </Button>
      )}
    </div>
  );
}
