import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { lazy, Suspense, useEffect } from 'react';
import { createBrowserRouter, Navigate, RouterProvider, useParams } from 'react-router';
import { AppShell } from './AppShell';
import { JourneyPage, OpeningProject } from './JourneyPage';
import { NotFound } from './NotFound';
import { ProjectsHome } from './ProjectsHome';
import { loadJourney, useJourney } from '@/journey/store';
import { furthestStep } from '@/journey/machine';
import { ExplorePage } from '@/explore/ExplorePage';
import { AreaReview } from '@/validate/AreaReview';
import { QueuePage } from '@/validate/QueuePage';
import { ValidateGate } from '@/validate/ValidateGate';

// Evidence (a secondary area, one quiet link in the avatar menu). Loaded on demand: it bundles the
// committed reports it reads its numbers from, and the journey must not carry them.
const EvidencePage = lazy(() => import('@/evidence/EvidencePage'));

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false },
  },
});

/** `/project/:id` opens the project where the designer left it (T043). */
function ProjectIndex() {
  const { projectId = '' } = useParams();
  const state = useJourney(projectId);
  useEffect(() => {
    if (!state) void loadJourney(projectId, null);
  }, [state, projectId]);
  if (!state) return <OpeningProject />;
  return <Navigate to={`/project/${projectId}/${furthestStep(state.context)}`} replace />;
}

const router = createBrowserRouter([
  {
    element: <AppShell />,
    children: [
      { index: true, element: <ProjectsHome /> },
      // Precedent explorer (US5): a secondary area, never part of the journey.
      { path: 'explore', element: <ExplorePage /> },
      // What we have measured: read from the committed reports, not typed in.
      {
        path: 'evidence',
        element: (
          <Suspense fallback={<main className="surface" data-surface="" />}>
            <EvidencePage />
          </Suspense>
        ),
      },
      { path: 'project/:projectId', element: <ProjectIndex /> },
      { path: 'project/:projectId/:step', element: <JourneyPage /> },
      // Validation window (feature 002): role-gated; others see the not-found page.
      {
        path: 'validate',
        element: (
          <ValidateGate>
            <QueuePage />
          </ValidateGate>
        ),
      },
      {
        path: 'validate/areas/:areaVersionId',
        element: (
          <ValidateGate>
            <AreaReview />
          </ValidateGate>
        ),
      },
      { path: '*', element: <NotFound /> },
    ],
  },
]);

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}
