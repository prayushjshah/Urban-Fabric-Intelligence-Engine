import { queryOptions } from '@tanstack/react-query';
import { api } from '@/api';

/** Shared queries for the site's building rules (Describe and Review read the same cache). */

export const suggestionsQuery = (siteId: string) =>
  queryOptions({
    queryKey: ['site', siteId, 'suggestions'],
    queryFn: () => api.siteSuggestions(siteId),
    staleTime: Infinity,
  });

export const codePacksQuery = () =>
  queryOptions({
    queryKey: ['codepacks'],
    queryFn: () => api.listCodePacks(),
    staleTime: Infinity,
  });

export const codeCheckQuery = (
  siteId: string,
  query: { code_pack?: string; zone?: string },
  version: string,
) =>
  queryOptions({
    queryKey: ['site', siteId, 'code-check', query.code_pack ?? '', query.zone ?? '', version],
    queryFn: () => api.codeCheck(siteId, query),
    staleTime: 60_000,
  });
