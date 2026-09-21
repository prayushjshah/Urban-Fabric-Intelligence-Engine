import type { ReactNode } from 'react';
import { Button, Disclosure, Drawer } from '@/design-system/components';
import { buildingsText, groupViolations, type ReportedRule } from './group';
import './violations.css';

/**
 * "Rules this design breaks" (one click from Refine's rules chip and from Export's notice,
 * RFC-0006): violations grouped by the clause they come from, the designer's own limits and the
 * site's limits. Each rule says what is wrong in plain words, how many buildings it affects and
 * whether a planner has verified the rule yet. Rule ids and the numbers sit one more click away
 * (Advanced, ui-disclosure.md). Opened from Export, the list ends with the way back to Refine.
 *
 * RFC-0018: the same list shows where an Explore mode design goes beyond the code it is reported
 * against (`title` / `description` say so; each rule carries its delta, e.g. "+29% beyond it").
 */
export function ViolationsDrawer({
  open,
  onOpenChange,
  violations,
  onBackToRefine,
  title = 'Rules this design breaks',
  description,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  violations: readonly ReportedRule[];
  /** Default: "Rules this design breaks". */
  title?: string;
  /** Default: how many rules are broken and where to fix them. */
  description?: string;
  /** Shown as the drawer's last action when the list is opened outside Refine (Export). */
  onBackToRefine?: () => void;
  /** More to show after the rules (Refine: what the brief asked for). */
  children?: ReactNode;
}) {
  const groups = groupViolations(violations);
  const count = violations.length;

  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      description={
        description ??
        (count === 1
          ? 'One rule is broken. Change the design in Refine to keep it.'
          : `${count} rules are broken, grouped by where they come from. Change the design in Refine to keep them.`)
      }
    >
      <div className="violations">
        {groups.map((group) => (
          <section key={group.key} className="violations__group" aria-label={group.title}>
            <h3 className="violations__title">{group.title}</h3>
            {group.source ? <p className="violations__source">{group.source}</p> : null}
            <ul className="rules__list">
              {group.items.map((item, i) => {
                const affected = buildingsText(item.buildings);
                return (
                  <li key={i} className="rules__item violations__item">
                    <p>{item.message}</p>
                    {item.delta ? (
                      <p className="rules__clause" data-testid="baseline-delta">
                        {item.delta} beyond it
                      </p>
                    ) : null}
                    {affected ? <p className="rules__clause">Affects {affected}</p> : null}
                    {item.unverified ? (
                      <p className="violations__review">Not yet verified by a planner</p>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          </section>
        ))}

        {groups.length ? (
          <Disclosure id="violations.details" label="Rule details">
            <ul className="violations__details">
              {groups.flatMap((group) =>
                group.items.map((item, i) => (
                  <li key={`${group.key}:${i}`}>
                    <span className="violations__details-numbers">{item.detail.numbers}</span>
                    {item.detail.ruleId ? (
                      <code className="violations__rule-id">{item.detail.ruleId}</code>
                    ) : (
                      <span>{group.title}</span>
                    )}
                  </li>
                )),
              )}
            </ul>
          </Disclosure>
        ) : null}

        {children}

        {onBackToRefine ? (
          <div className="violations__actions">
            <Button
              variant="secondary"
              onClick={() => {
                onOpenChange(false);
                onBackToRefine();
              }}
            >
              Back to refine to fix it
            </Button>
          </div>
        ) : null}
      </div>
    </Drawer>
  );
}
