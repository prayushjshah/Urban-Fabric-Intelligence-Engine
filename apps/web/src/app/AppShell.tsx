import { useEffect } from 'react';
import { Link, Outlet, useLocation, useParams } from 'react-router';
import { Stepper } from '@/design-system/components';
import { isStep, STEP_LABELS, STEPS } from '@/journey/machine';
import { AvatarMenu } from './AvatarMenu';
import { useProjectMode, useProjectName } from './queries';
import './session';

const STEPPER_STEPS = STEPS.map((id) => ({ id, label: STEP_LABELS[id] }));

/** Keyboard: "/" focuses the brief or chat box on any screen that has one. */
function useSlashFocus() {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== '/' || event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return;
      const box = document.querySelector<HTMLElement>('[data-slash-focus]');
      if (box) {
        event.preventDefault();
        box.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
}

const MODE_BADGE = {
  explore: {
    label: 'Explore mode',
    title:
      'Explore mode: the building rules are not applied. Each design is reported against them, with the difference. Change it in the building rules on Describe.',
  },
  comply: {
    label: 'Comply mode',
    title:
      'Comply mode: the building rules bind, and a design that breaks one says so. Change it in the building rules on Describe.',
  },
} as const;

/**
 * Global chrome (budget 3): product mark (home), project name, read-only stepper, avatar menu.
 * No persistent toolbars or docked panels. Beside the project name, a static (not focusable)
 * badge says how the rules apply to new designs (RFC-0018); it is not a control.
 */
export function AppShell() {
  const { projectId, step } = useParams();
  const projectName = useProjectName(projectId);
  const { mode } = useProjectMode(projectId);
  const badge = mode ? MODE_BADGE[mode] : null;
  const location = useLocation();
  useSlashFocus();

  useEffect(() => {
    const title = projectName ? `${projectName} · Pingala` : 'Pingala';
    document.title = isStep(step) ? `${STEP_LABELS[step]} · ${title}` : title;
  }, [projectName, step]);

  return (
    <div className="app">
      <a className="skip-link" href="#surface">
        Skip to content
      </a>
      <header className="chrome" data-chrome="">
        <div className="chrome__left">
          <Link to="/" className="chrome__mark" aria-label="Pingala — all projects">
            <svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true">
              <rect width="32" height="32" rx="8" fill="var(--color-accent)" />
              <path
                d="M9 23V12l7-4 7 4v11"
                fill="none"
                stroke="var(--color-accent-text)"
                strokeWidth="2.4"
                strokeLinejoin="round"
              />
              <path
                d="M13 23v-6h6v6"
                fill="none"
                stroke="var(--color-accent-text)"
                strokeWidth="2.4"
              />
            </svg>
            <span className="chrome__wordmark" aria-hidden="true">
              Pingala
            </span>
          </Link>
          {projectId ? (
            <>
              <span className="chrome__divider" aria-hidden="true" />
              <p className="chrome__project" title={projectName}>
                {projectName ?? ' '}
              </p>
              {badge ? (
                <span
                  className={`chrome__mode chrome__mode--${mode}`}
                  data-testid="design-mode"
                  title={badge.title}
                >
                  {badge.label}
                  <span className="visually-hidden">. {badge.title}</span>
                </span>
              ) : null}
            </>
          ) : null}
        </div>
        <div className="chrome__center">
          {isStep(step) ? <Stepper steps={STEPPER_STEPS} currentId={step} /> : null}
        </div>
        <div className="chrome__right">
          <AvatarMenu />
        </div>
      </header>
      <div
        className="app__body"
        id="surface"
        key={location.pathname.split('/').slice(0, 3).join('/')}
      >
        <Outlet />
      </div>
    </div>
  );
}
