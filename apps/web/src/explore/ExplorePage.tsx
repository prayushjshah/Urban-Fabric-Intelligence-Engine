import { useQueryClient } from '@tanstack/react-query';
import { lazy, Suspense, useEffect, useId, useMemo, useState, type FormEvent } from 'react';
import { useNavigate, useSearchParams } from 'react-router';
import { api, ApiError, type PrecedentPlace } from '@/api';
import { projectKeys } from '@/app/queries';
import { ErrorNotice } from '@/design-system/components';
import { referencesStore } from '@/journey/references';
import {
  filterPlaces,
  formOptions,
  regionLabel,
  regionOptions,
  relevantMatches,
  statusWord,
} from './places';
import { PlaceCard } from './PlaceCard';
import { useFabricSearch, usePlaces } from './queries';
import './explore.css';

const ExploreMap = lazy(() => import('./ExploreMap'));

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/**
 * Explore cities (US5, ui-disclosure.md "Precedent explorer"). Default view (budget 5): the world
 * map with one dot per library place, "Find fabric like…", Region and Form filters, and "Show as
 * list" (the keyboard path to every place). Picking a place opens its card with the one primary
 * action, "Use in a brief". No data-source or licence badges (owner decision): only the status.
 */
export function ExplorePage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const fromProject = params.get('project');
  const searchId = useId();
  const listId = useId();

  const places = usePlaces();
  const [draft, setDraft] = useState('');
  const [query, setQuery] = useState('');
  const [region, setRegion] = useState('');
  const [form, setForm] = useState('');
  const [listOpen, setListOpen] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [using, setUsing] = useState(false);
  const [useError, setUseError] = useState<string | null>(null);

  useEffect(() => {
    document.title = 'Explore cities · Pingala';
  }, []);

  const all = useMemo(() => places.data?.samples ?? [], [places.data]);
  const visible = useMemo(() => filterPlaces(all, region, form), [all, region, form]);
  const search = useFabricSearch(query, region, form);
  const matches = useMemo(
    () => (query && search.data ? relevantMatches(search.data) : null),
    [query, search.data],
  );
  const byId = useMemo(() => new Map(all.map((p) => [p.sample_id, p])), [all]);
  const highlighted = matches ? matches.map((m) => m.sample_id) : null;
  const selected = selectedId ? (byId.get(selectedId) ?? null) : null;

  const listed: PrecedentPlace[] = matches
    ? matches.map((m) => byId.get(m.sample_id)).filter((p): p is PrecedentPlace => !!p)
    : [...visible].sort((a, b) => a.display_name.localeCompare(b.display_name));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setQuery(draft.trim());
    setSelectedId(null);
  };

  const addToBrief = async (place: PrecedentPlace) => {
    setUsing(true);
    setUseError(null);
    const reference = { sample_id: place.sample_id, name: place.display_name };
    try {
      let projectId = fromProject;
      if (!projectId) {
        const project = await api.createProject({ name: 'Untitled project' });
        await queryClient.invalidateQueries({ queryKey: projectKeys.all });
        projectId = project.id;
      }
      referencesStore.getState().add(projectId, reference);
      navigate(`/project/${projectId}/describe`);
    } catch (error) {
      setUseError(error instanceof ApiError ? error.problem.message : 'Try again in a moment.');
      setUsing(false);
    }
  };

  const regions = regionOptions(all);
  const forms = formOptions(all);
  const provisional = visible.filter((p) => p.data_status === 'provisional').length;
  const status = query
    ? search.isPending
      ? 'Searching…'
      : search.isError
        ? "The search didn't run. Try again."
        : matches && matches.length
          ? `${count(matches.length, 'place', 'places')} like “${query}”`
          : `No close matches for “${query}”. Try other words.`
    : places.data
      ? `${count(visible.length, 'place', 'places')}${
          provisional ? ` · ${provisional} provisional` : ''
        }`
      : '';

  return (
    <main className="surface surface--explore" data-surface="" aria-labelledby="explore-title">
      <div className="explore">
        <section className="explore__panel" aria-label="Search and filters">
          <h1 id="explore-title" className="explore__title">
            Explore cities
          </h1>
          <form role="search" className="explore__search" onSubmit={submit}>
            <label htmlFor={searchId} className="visually-hidden">
              Find fabric like…
            </label>
            <input
              id={searchId}
              type="search"
              className="ds-input ds-input--lg"
              placeholder="Find fabric like… narrow lanes around courtyards"
              value={draft}
              data-slash-focus=""
              onChange={(e) => {
                setDraft(e.target.value);
                if (!e.target.value.trim()) setQuery('');
              }}
            />
          </form>
          <div className="explore__filters">
            <label className="explore__filter">
              <span className="visually-hidden">Region</span>
              <select
                className="ds-input"
                value={region}
                onChange={(e) => setRegion(e.target.value)}
              >
                <option value="">Any region</option>
                {regions.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label} ({o.count})
                  </option>
                ))}
              </select>
            </label>
            <label className="explore__filter">
              <span className="visually-hidden">Form</span>
              <select className="ds-input" value={form} onChange={(e) => setForm(e.target.value)}>
                <option value="">Any form</option>
                {forms.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label} ({o.count})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className="explore__status" role="status">
            {status}
          </p>
          <button
            type="button"
            className="ds-button ds-button--quiet ds-button--sm explore__list-toggle"
            aria-expanded={listOpen}
            aria-controls={listId}
            onClick={() => setListOpen((o) => !o)}
          >
            {listOpen ? 'Hide list' : 'Show as list'}
          </button>
          <div id={listId} hidden={!listOpen} className="explore__list-wrap">
            {listOpen ? (
              <ul className="explore__list" aria-label="Places">
                {listed.map((p) => (
                  <li key={p.sample_id}>
                    <button
                      type="button"
                      className="explore__list-item"
                      aria-current={p.sample_id === selectedId || undefined}
                      onClick={() => setSelectedId(p.sample_id)}
                    >
                      <span className="explore__list-name">{p.display_name}</span>
                      <span className="explore__list-meta">
                        {regionLabel(p.region)} · {statusWord(p)}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        </section>

        <div className="explore__map">
          {places.isError ? (
            <ErrorNotice
              title="We couldn't load the city library."
              message="Check your connection, then reload the page."
            />
          ) : (
            <Suspense fallback={<div className="explore-map explore-map--loading" />}>
              <ExploreMap
                places={visible}
                highlighted={highlighted}
                selectedId={selectedId}
                onSelect={setSelectedId}
                fitKey={`${region}|${form}|${query}|${matches?.length ?? 'all'}|${all.length}`}
              />
            </Suspense>
          )}
          <p className="explore__legend">
            <span className="explore__legend-dot explore__legend-dot--validated" /> Validated
            <span className="explore__legend-dot explore__legend-dot--provisional" /> Provisional
          </p>
        </div>

        {selected ? (
          <PlaceCard
            key={selected.sample_id}
            place={selected}
            busy={using}
            error={useError}
            target={fromProject ? 'current' : 'new'}
            onUse={() => void addToBrief(selected)}
            onClose={() => setSelectedId(null)}
          />
        ) : null}
      </div>
    </main>
  );
}
