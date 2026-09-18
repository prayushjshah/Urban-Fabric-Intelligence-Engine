import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { api } from '@/api';

export const exploreKeys = {
  places: ['precedents', 'places'] as const,
  detail: (id: string) => ['precedents', 'detail', id] as const,
  search: (query: string, region: string, form: string) =>
    ['precedents', 'explore-search', query, region, form] as const,
};

/** Every library place (the map's dots). */
export const usePlaces = () =>
  useQuery({ queryKey: exploreKeys.places, queryFn: () => api.listPrecedents() });

/** One place's card: headline, metrics, plan preview. */
export const usePlaceDetail = (id: string | null) =>
  useQuery({
    queryKey: exploreKeys.detail(id ?? ''),
    queryFn: () => api.getPrecedent(id ?? ''),
    enabled: !!id,
    staleTime: 5 * 60_000,
  });

/** "Find fabric like…": ranked matches within the chosen filters. */
export const useFabricSearch = (query: string, region: string, form: string) =>
  useQuery({
    queryKey: exploreKeys.search(query, region, form),
    queryFn: () =>
      api.searchPrecedents(query, 20, {
        filters: {
          ...(region ? { region } : {}),
          ...(form ? { style: form } : {}),
        },
      }),
    enabled: query.trim().length > 0,
    placeholderData: keepPreviousData,
  });
