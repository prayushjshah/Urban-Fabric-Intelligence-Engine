import { useQuery } from '@tanstack/react-query';
import { api } from '@/api';

/** Asked vs delivered for a design; quiet on failure (it only explains, it never blocks). */
export function useBriefGap(variantId: string) {
  return useQuery({
    queryKey: ['brief-gap', variantId],
    queryFn: () => api.briefGap(variantId),
    enabled: variantId !== '',
    staleTime: Infinity,
    retry: false,
  });
}
