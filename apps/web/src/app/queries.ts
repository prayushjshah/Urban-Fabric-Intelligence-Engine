import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api';
import type { Confidentiality, Project } from '@/api/types';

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

/**
 * The project's confidentiality setting (RFC-0003) and a way to change it. `project` is
 * undefined until the project list has loaded or when the project is unknown.
 */
export function useProjectConfidentiality(projectId: string | undefined) {
  const queryClient = useQueryClient();
  const { data } = useProjects();
  const project = projectId ? data?.find((p) => p.id === projectId) : undefined;
  const update = useMutation({
    mutationFn: (confidentiality: Confidentiality) =>
      api.updateProject(projectId ?? '', { confidentiality }),
    onSuccess: (next) => {
      queryClient.setQueryData<Project[]>(projectKeys.all, (list) =>
        list?.map((p) => (p.id === next.id ? { ...p, confidentiality: next.confidentiality } : p)),
      );
    },
  });
  return {
    project,
    restricted: project?.confidentiality === 'restricted',
    setRestricted: (restricted: boolean) => update.mutate(restricted ? 'restricted' : 'standard'),
    pending: update.isPending,
    failed: update.isError,
  };
}
