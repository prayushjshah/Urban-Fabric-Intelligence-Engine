import { createStore, useStore } from 'zustand';

/**
 * Reference places a designer picked for a project's next brief ("Use in a brief" in Explore
 * cities, or the reference chips on Describe). They travel with the brief as
 * `reference_sample_ids` (public API `BriefCreate`) when "Read my brief" runs.
 */
export interface ReferencePlace {
  sample_id: string;
  name: string;
}

interface ReferencesStore {
  byProject: Record<string, ReferencePlace[]>;
  add: (projectId: string, place: ReferencePlace) => void;
  remove: (projectId: string, sampleId: string) => void;
}

/** The brief accepts at most 20 references (public API). */
export const MAX_REFERENCES = 20;

export const referencesStore = createStore<ReferencesStore>()((set, get) => ({
  byProject: {},
  add: (projectId, place) => {
    const current = get().byProject[projectId] ?? [];
    if (current.some((p) => p.sample_id === place.sample_id)) return;
    const next = [...current, place].slice(-MAX_REFERENCES);
    set({ byProject: { ...get().byProject, [projectId]: next } });
  },
  remove: (projectId, sampleId) => {
    const current = get().byProject[projectId] ?? [];
    set({
      byProject: {
        ...get().byProject,
        [projectId]: current.filter((p) => p.sample_id !== sampleId),
      },
    });
  },
}));

const EMPTY: ReferencePlace[] = [];

export const useReferences = (projectId: string) =>
  useStore(referencesStore, (s) => s.byProject[projectId] ?? EMPTY);
