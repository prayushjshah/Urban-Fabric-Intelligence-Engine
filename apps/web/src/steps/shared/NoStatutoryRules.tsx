import { useEffect, useRef, useState } from 'react';
import { Button } from '@/design-system/components';
import { NO_RULES_MESSAGE, REQUEST_THANKS } from './noRules';

/** Sites whose designer already asked (this browser session only; nothing is sent yet). */
const REQUESTED = new Set<string>();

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
        <Button
          variant="quiet"
          size="sm"
          onClick={() => {
            setRequested(true);
            setJustRequested(true);
          }}
        >
          Request guidelines for this area
        </Button>
      )}
    </div>
  );
}
