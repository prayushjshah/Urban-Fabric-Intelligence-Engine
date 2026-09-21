import type { SiteJurisdiction } from '@/api';

export const NO_RULES_MESSAGE =
  "Statutory guidelines for this location aren't in Pingala yet, so designs aren't checked against local rules.";

export const REQUEST_THANKS =
  "Thanks — noted. We'll let you know when rules for this area are added.";

/** Whether the site's location is outside every code pack Pingala can check. */
export function notCovered(jurisdiction: SiteJurisdiction | undefined | null): boolean {
  return !!jurisdiction && !jurisdiction.covered;
}
