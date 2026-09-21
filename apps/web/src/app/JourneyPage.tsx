import { useEffect, useRef, type ComponentType } from 'react';
import { Navigate, useNavigate, useParams } from 'react-router';
import { DataNoticeHost } from '@/features/notices/DataNotice';
import { isStep, resolveStep, type Step } from '@/journey/machine';
import { journeyStore, loadJourney, sendJourney, useJourney } from '@/journey/store';
import { DescribeStep } from '@/steps/DescribeStep';
import { ExportStep } from '@/steps/ExportStep';
import { GenerateStep } from '@/steps/GenerateStep';
import { RefineStep } from '@/steps/RefineStep';
import { ReviewStep } from '@/steps/ReviewStep';

export interface StepProps {
  projectId: string;
}

const SURFACES: Record<Step, ComponentType<StepProps>> = {
  describe: DescribeStep,
  review: ReviewStep,
  generate: GenerateStep,
  refine: RefineStep,
  export: ExportStep,
};

/** Quiet placeholder while a project's journey is rebuilt from the server (no controls). */
export function OpeningProject() {
  return (
    <main className="surface surface--opening" data-surface="" aria-busy="true">
      <div className="surface__content">
        <p className="muted opening-note" role="status">
          Opening your project…
        </p>
      </div>
    </main>
  );
}

/**
 * Hosts the journey for one project. The machine's step is the source of truth; the URL mirrors
 * it. Only the current step's surface is mounted. A project not in memory (a reload, a link, a
 * project made elsewhere) is rebuilt from the server first (T043).
 */
export function JourneyPage() {
  const { projectId = '', step: urlStep } = useParams();
  const navigate = useNavigate();
  const requested: Step = isStep(urlStep) ? urlStep : 'describe';
  const state = useJourney(projectId);

  useEffect(() => {
    if (!state && isStep(urlStep)) void loadJourney(projectId, urlStep);
  }, [state, projectId, urlStep]);

  // URL → machine: a changed URL (back/forward, deep link) asks the machine to move.
  useEffect(() => {
    const current = journeyStore.getState().journeys[projectId];
    if (!current || current.step === requested) return;
    const next = sendJourney(projectId, { type: 'GO_TO', step: requested });
    if (next.step !== requested) {
      navigate(`/project/${projectId}/${resolveStep(requested, next.context)}`, { replace: true });
    }
  }, [projectId, requested, navigate]);

  // Machine → URL: when an event moves the journey (e.g. generation finished), follow it. A
  // journey just rebuilt from the server may open elsewhere than the URL asked: replace it.
  const lastStep = useRef(state?.step);
  useEffect(() => {
    if (!state) return;
    if (lastStep.current !== state.step) {
      const opened = lastStep.current === undefined;
      lastStep.current = state.step;
      if (state.step !== requested) {
        navigate(`/project/${projectId}/${state.step}`, { replace: opened });
      }
    }
  }, [state, requested, projectId, navigate]);

  if (!isStep(urlStep)) return <Navigate to={`/project/${projectId}`} replace />;
  if (!state) return <OpeningProject />;

  const Surface = SURFACES[state.step];
  return (
    <>
      <Surface key={state.step} projectId={projectId} />
      <DataNoticeHost projectId={projectId} />
    </>
  );
}
