import { useQuery } from '@tanstack/react-query';
import { api, type ItemValue, type ReviewLayer, type ReviewQueueArea } from '@/api';

export const validateKeys = {
  all: ['validate'] as const,
  queue: ['validate', 'queue'] as const,
  area: (id: string) => ['validate', 'area', id] as const,
  items: (id: string, layer: ReviewLayer) => ['validate', 'items', id, layer] as const,
  history: (id: string) => ['validate', 'history', id] as const,
  settings: ['validate', 'settings'] as const,
};

export function useReviewQueue() {
  return useQuery({ queryKey: validateKeys.queue, queryFn: () => api.reviewQueue(), staleTime: 0 });
}

export function useReviewArea(id: string) {
  return useQuery({
    queryKey: validateKeys.area(id),
    queryFn: () => api.reviewArea(id),
    staleTime: 0,
    retry: false,
  });
}

export function useLayerItems(id: string, layer: ReviewLayer, enabled: boolean) {
  return useQuery({
    queryKey: validateKeys.items(id, layer),
    queryFn: () => api.layerItems(id, layer),
    enabled,
    staleTime: 0,
  });
}

export function useAreaHistory(id: string | null) {
  return useQuery({
    queryKey: validateKeys.history(id ?? ''),
    queryFn: () => api.areaHistory(id ?? ''),
    enabled: !!id,
    staleTime: 0,
  });
}

export type QueueFilter = 'all' | 'mine' | 'second';

export const QUEUE_FILTERS: { value: QueueFilter; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'mine', label: 'Mine' },
  { value: 'second', label: 'Needs second review' },
];

export function filterQueue(areas: ReviewQueueArea[], filter: QueueFilter): ReviewQueueArea[] {
  if (filter === 'mine') return areas.filter((a) => a.mine);
  if (filter === 'second') return areas.filter((a) => a.status === 'awaiting_reviews');
  return areas;
}

const nf = new Intl.NumberFormat('en', { maximumFractionDigits: 1 });

/** "12 m", "7 floors", "Garden reservation". */
export function formatItemValue(value: Pick<ItemValue, 'value' | 'unit'>): string {
  if (typeof value.value === 'number') {
    if (value.unit === 'floors')
      return `${nf.format(value.value)} floor${value.value === 1 ? '' : 's'}`;
    if (value.unit === 'm') return `${nf.format(value.value)} m`;
    return nf.format(value.value);
  }
  return value.value;
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export const STATUS_WORDS: Record<ReviewQueueArea['status'], string> = {
  awaiting_first_review: 'Needs first review',
  awaiting_reviews: 'Needs second review',
  returned: 'Returned to review',
  merged: 'Verified',
};
