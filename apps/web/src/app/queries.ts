import { useQuery } from '@tanstack/react-query';
import { api } from '@/api';

export const projectKeys = {
  all: ['projects'] as const,
};

export function useProjects() {
  return useQuery({ queryKey: projectKeys.all, queryFn: () => api.listProjects() });
}

export function useProjectName(projectId: string | undefined): string | undefined {
  const { data } = useProjects();
  if (!projectId) return undefined;
  return data?.find((p) => p.id === projectId)?.name ?? (data ? 'Untitled project' : undefined);
}
