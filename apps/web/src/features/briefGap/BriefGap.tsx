import type { BriefGap, BriefGapItem } from '@/api';
import { CODE_PACK_SHORT } from '@/journey/siteRules';
import { Drawer } from '@/design-system/components';
import './briefGap.css';

function reasonLine(item: BriefGapItem): string | null {
  const ref = item.reason?.code_ref;
  if (!ref) return item.reason?.source === 'user' ? 'Your own limit' : null;
  const pack = CODE_PACK_SHORT[ref.pack] ?? ref.pack.toUpperCase();
  return `${pack} · ${ref.clause}`;
}

/** The list of what the brief asked for, what the design gives and the rule that holds it back. */
export function BriefGapList({ gap }: { gap: BriefGap }) {
  return (
    <ul className="brief-gap__list">
      {gap.items.map((item) => {
        const reason = reasonLine(item);
        return (
          <li key={item.topic} className={`brief-gap__item brief-gap__item--${item.status}`}>
            <p className="brief-gap__asked">
              <span className="brief-gap__status">
                {item.status === 'met' ? 'Delivered' : 'Held back'}
              </span>
              {item.asked}
            </p>
            <p>{item.text}</p>
            {reason ? <p className="brief-gap__clause">{reason}</p> : null}
            {item.reason?.review_status && item.reason.review_status !== 'verified' ? (
              <p className="brief-gap__review">Not yet verified by a planner</p>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

/** One click from Refine's gap line: every ask of the brief, met or held back, and why. */
export function BriefGapDrawer({
  open,
  onOpenChange,
  gap,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  gap: BriefGap;
}) {
  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title="What you asked for"
      description="What the brief asked for, what this design gives, and the rule that holds it back."
    >
      <BriefGapList gap={gap} />
    </Drawer>
  );
}

/**
 * Refine, only when the design falls short of the brief: one quiet line naming the most important
 * gap and the rule behind it (Constitution V: never silent), and — unless the "Breaks N rules"
 * control is already on screen — one "What you asked for" control opening the full list. With
 * broken rules, the list is in that drawer instead, keeping the screen within its budget.
 */
export function BriefGapLine({
  gap,
  showDetails,
  onDetails,
}: {
  gap: BriefGap;
  showDetails: boolean;
  onDetails: () => void;
}) {
  if (!gap.headline) return null;
  return (
    <div className="brief-gap" role="note" aria-label="What the brief asked for">
      <p className="brief-gap__text">{gap.headline}</p>
      {showDetails ? (
        <button
          type="button"
          className="brief-gap__more"
          aria-haspopup="dialog"
          onClick={onDetails}
        >
          What you asked for
        </button>
      ) : null}
    </div>
  );
}
