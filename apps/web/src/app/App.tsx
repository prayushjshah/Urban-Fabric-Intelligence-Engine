import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createBrowserRouter, Navigate, RouterProvider, useParams } from 'react-router';
import { AppShell } from './AppShell';
import { JourneyPage } from './JourneyPage';
import { NotFound } from './NotFound';
import { ProjectsHome } from './ProjectsHome';
import { journeyStore } from '@/journey/store';
import { furthestStep } from '@/journey/machine';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false },
  },
});

function ProjectIndex() {
  const { projectId = '' } = useParams();
  const state = journeyStore.getState().ensure(projectId, 'describe');
  return <Navigate to={`/project/${projectId}/${furthestStep(state.context)}`} replace />;
}

const router = createBrowserRouter([
  {
    element: <AppShell />,
    children: [
      { index: true, element: <ProjectsHome /> },
      { path: 'project/:projectId', element: <ProjectIndex /> },
      { path: 'project/:projectId/:step', element: <JourneyPage /> },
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
