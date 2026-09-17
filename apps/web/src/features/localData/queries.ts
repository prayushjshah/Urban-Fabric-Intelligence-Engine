import { useQuery } from '@tanstack/react-query';
import { api, type Capability, type DataStatus, type LocalDataStatusKind } from '@/api';

export const localDataKeys = {
  status: (projectId: string) => ['local-data', projectId] as const,
  capabilities: ['me', 'capabilities'] as const,
};

/** Poll while local data is being collected (plain progress on the chip). */
export const COLLECTING_POLL_MS = 1000;

export function useDataStatus(projectId: string, enabled = true) {
  return useQuery({
    queryKey: localDataKeys.status(projectId),
    queryFn: () => api.getDataStatus(projectId),
    enabled: enabled && !!projectId,
    staleTime: 5_000,
    retry: false,
    refetchInterval: (query) =>
      query.state.data?.status === 'collecting' ? COLLECTING_POLL_MS : false,
  });
}

/** Statuses under which designs must say the data isn't checked yet (FR-022). */
export const isProvisional = (status: LocalDataStatusKind | undefined): boolean =>
  status === 'collecting' || status === 'provisional' || status === 'returned_to_review';

export const provisionalOf = (data: DataStatus | undefined) => isProvisional(data?.status);

export function useCapabilities() {
  return useQuery({
    queryKey: localDataKeys.capabilities,
    queryFn: () => api.getCapabilities(),
    staleTime: 60_000,
    retry: false,
  });
}

export const hasCapability = (caps: readonly Capability[] | undefined, capability: Capability) =>
  !!caps?.includes(capability);
