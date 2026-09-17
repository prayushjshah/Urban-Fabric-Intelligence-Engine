export interface StepperProps {
  steps: readonly { id: string; label: string }[];
  currentId: string;
}

/** Read-only journey progress. Deliberately not interactive (chrome budget). */
export function Stepper({ steps, currentId }: StepperProps) {
  const currentIndex = steps.findIndex((s) => s.id === currentId);
  return (
    <nav aria-label="Progress" className="ds-stepper">
      <ol>
        {steps.map((step, i) => {
          const state = i < currentIndex ? 'done' : i === currentIndex ? 'current' : 'upcoming';
          return (
            <li
              key={step.id}
              className={`ds-stepper__step is-${state}`}
              aria-current={state === 'current' ? 'step' : undefined}
            >
              <span className="ds-stepper__dot" aria-hidden="true">
                {state === 'done' ? (
                  <svg width="10" height="10" viewBox="0 0 10 10">
                    <path
                      d="M2 5.2l2 2 4-4.4"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.6"
                    />
                  </svg>
                ) : (
                  i + 1
                )}
              </span>
              <span className="ds-stepper__label">
                {step.label}
                {state === 'done' ? <span className="visually-hidden"> (done)</span> : null}
              </span>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
