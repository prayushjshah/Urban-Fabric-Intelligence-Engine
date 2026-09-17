import { useEffect, useRef, type ComponentType } from 'react';
import { Navigate, useNavigate, useParams } from 'react-router';
import { DataNoticeHost } from '@/features/notices/DataNotice';
import { isStep, resolveStep, type Step } from '@/journey/machine';
import { journeyStore, sendJourney, useJourney } from '@/journey/store';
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

/**
 * Hosts the journey for one project. The machine's step is the source of truth; the URL mirrors
 * it. Only the current step's surface is mounted.
 */
export function JourneyPage() {
  const { projectId = '', step: urlStep } = useParams();
  const navigate = useNavigate();
  const requested: Step = isStep(urlStep) ? urlStep : 'describe';

  // Create (or seed, in mock mode) the journey synchronously on first visit.
  const existing = journeyStore.getState().journeys[projectId];
  if (!existing && isStep(urlStep)) journeyStore.getState().ensure(projectId, requested);
  const state = useJourney(projectId);

  // URL → machine: a changed URL (back/forward, deep link) asks the machine to move.
  useEffect(() => {
    const current = journeyStore.getState().journeys[projectId];
    if (!current || current.step === requested) return;
    const next = sendJourney(projectId, { type: 'GO_TO', step: requested });
    if (next.step !== requested) {
      navigate(`/project/${projectId}/${resolveStep(requested, next.context)}`, { replace: true });
    }
  }, [projectId, requested, navigate]);

  // Machine → URL: when an event moves the journey (e.g. generation finished), follow it.
  const lastStep = useRef(state?.step);
  useEffect(() => {
    if (!state) return;
    if (lastStep.current !== state.step) {
      lastStep.current = state.step;
      if (state.step !== requested) navigate(`/project/${projectId}/${state.step}`);
    }
  }, [state, requested, projectId, navigate]);

  if (!isStep(urlStep)) return <Navigate to={`/project/${projectId}`} replace />;
  if (!state) return null;

  const Surface = SURFACES[state.step];
  return (
    <>
      <Surface key={state.step} projectId={projectId} />
      <DataNoticeHost projectId={projectId} />
    </>
  );
}
