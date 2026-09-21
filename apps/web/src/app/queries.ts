import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/api';
import type { Confidentiality, DesignMode, Project } from '@/api/types';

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

/**
 * RFC-0018: how the rules apply to the project's new designs (Explore mode / Comply mode) and a
 * way to change it. Designs already made keep their own mode, so switching never relabels them.
 * `mode` is undefined until the project list has loaded or when the project is unknown; a known
 * project without a mode was made before RFC-0018 and is in Comply mode.
 */
export function useProjectMode(projectId: string | undefined) {
  const queryClient = useQueryClient();
  const { data } = useProjects();
  const project = projectId ? data?.find((p) => p.id === projectId) : undefined;
  const update = useMutation({
    mutationFn: (mode: DesignMode) => api.updateProject(projectId ?? '', { mode }),
    onSuccess: (next) => {
      queryClient.setQueryData<Project[]>(projectKeys.all, (list) =>
        list?.map((p) => (p.id === next.id ? { ...p, mode: next.mode } : p)),
      );
      void queryClient.invalidateQueries({ queryKey: projectKeys.all });
    },
  });
  const mode: DesignMode | undefined = project ? (project.mode ?? 'comply') : undefined;
  return {
    mode,
    setMode: (next: DesignMode) => update.mutate(next),
    pending: update.isPending,
    failed: update.isError,
  };
}
