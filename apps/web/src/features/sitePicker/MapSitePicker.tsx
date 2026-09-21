import * as Dialog from '@radix-ui/react-dialog';
import {
  useCallback,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from 'react';
import { api, ApiError, type GeocodeResult, type Polygon } from '@/api';
import { Button, ErrorNotice, PrimaryButton } from '@/design-system/components';
import { usePreferences } from '@/state/preferences';
import { formatSiteArea } from '@/steps/shared/labels';
import DrawMap, { type DrawMapHandle } from './DrawMap';
import { checkRing, formatLength, toPolygon, type LngLat } from './geo';
import './sitePicker.css';

export interface MapSitePickerProps {
  /** Keeps an unfinished drawing if the picker is closed and opened again. */
  projectId: string;
  busy: boolean;
  /** A problem creating the site (shown in the picker, which stays open). */
  error: string | null;
  onUse: (polygon: Polygon) => void;
  onCancel: () => void;
}

interface Draft {
  vertices: LngLat[];
  closed: boolean;
}

/** Unfinished drawings per project, for this page session only. */
const drafts = new Map<string, Draft>();

type MapStatus = 'loading' | 'ready' | 'unsupported' | 'offline';

const MAP_UNAVAILABLE: Record<'unsupported' | 'offline', string> = {
  unsupported:
    "The map can't be shown on this device. Close this and upload your site boundary as a file instead.",
  offline:
    "The map couldn't load. Check your connection and try again, or close this and upload your site boundary as a file.",
};

const errorText = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.problem.message : fallback;

/**
 * The map site picker (Describe → "or draw on map"): find the real site on an open basemap and
 * draw its boundary. Clutter-free default (ui-disclosure.md Step 1): search box, "Use my
 * location", "Draw boundary", the map and the primary "Use this site" — 6 controls with Close.
 * While drawing, "Draw boundary" gives way to "Undo last point" and "Clear" (7).
 *
 * "Use this site" hands the drawn WGS84 polygon to the usual site API, so site processing, local
 * data collection and the building-rule suggestion run exactly as for an uploaded file.
 */
export default function MapSitePicker({
  projectId,
  busy,
  error,
  onUse,
  onCancel,
}: MapSitePickerProps) {
  const units = usePreferences((s) => s.units);
  const mapHandle = useRef<DrawMapHandle>(null);
  const [mapStatus, setMapStatus] = useState<MapStatus>('loading');
  const [draft, setDraftState] = useState<Draft>(
    () => drafts.get(projectId) ?? { vertices: [], closed: false },
  );
  const [drawing, setDrawing] = useState(() => (drafts.get(projectId)?.vertices.length ?? 0) > 0);
  const setDraft = useCallback(
    (next: Draft | ((d: Draft) => Draft)) =>
      setDraftState((current) => {
        const value = typeof next === 'function' ? next(current) : next;
        drafts.set(projectId, value);
        return value;
      }),
    [projectId],
  );

  // ---- place search (one request per submit; the geocoder's policy forbids autocomplete)
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<GeocodeResult[] | null>(null);
  const [searchNote, setSearchNote] = useState('');
  const [active, setActive] = useState(0);
  const lastQuery = useRef('');
  const resultRefs = useRef<(HTMLLIElement | null)[]>([]);

  const search = async (event: FormEvent) => {
    event.preventDefault();
    const q = query.trim();
    if (q.length < 2 || searching) return;
    if (q === lastQuery.current && results) return; // same search: keep the answer
    lastQuery.current = q;
    setSearching(true);
    setSearchNote('Searching…');
    try {
      const found = await api.geocode(q);
      setResults(found);
      setActive(0);
      setSearchNote(
        found.length
          ? `${found.length} place${found.length === 1 ? '' : 's'} found. Choose one to go there.`
          : `No places found for “${q}”. Try a nearby landmark, area or city.`,
      );
      if (found.length === 1) goTo(found[0] as GeocodeResult);
    } catch (e) {
      lastQuery.current = '';
      setResults(null);
      setSearchNote(errorText(e, "Place search isn't available right now. Move the map yourself."));
    } finally {
      setSearching(false);
    }
  };

  const goTo = (place: GeocodeResult) => {
    mapHandle.current?.show([place.lon, place.lat], place.bbox);
    setResults(null);
    setSearchNote(`Showing ${place.name}.`);
  };

  const onResultKey = (event: KeyboardEvent<HTMLUListElement>) => {
    if (!results?.length) return;
    let next = active;
    if (event.key === 'ArrowDown') next = Math.min(active + 1, results.length - 1);
    else if (event.key === 'ArrowUp') next = Math.max(active - 1, 0);
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = results.length - 1;
    else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      goTo(results[active] as GeocodeResult);
      return;
    } else return;
    event.preventDefault();
    setActive(next);
    resultRefs.current[next]?.focus();
  };

  // ---- "Use my location" (browser permission prompt; only on click)
  const [locating, setLocating] = useState(false);
  const locate = () => {
    if (!('geolocation' in navigator)) {
      setSearchNote("This browser can't share your location. Search for the place instead.");
      return;
    }
    setLocating(true);
    setSearchNote('Finding your location…');
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setLocating(false);
        mapHandle.current?.show([position.coords.longitude, position.coords.latitude]);
        setSearchNote('Showing your location.');
      },
      () => {
        setLocating(false);
        setSearchNote("We couldn't get your location. Search for the place instead.");
      },
      { enableHighAccuracy: false, timeout: 10_000, maximumAge: 60_000 },
    );
  };

  // ---- drawing
  const { vertices, closed } = draft;
  const check = closed ? checkRing(vertices) : null;
  const add = useCallback(
    (point: LngLat) => setDraft((d) => (d.closed ? d : { ...d, vertices: [...d.vertices, point] })),
    [setDraft],
  );
  const closeRing = useCallback(
    () => setDraft((d) => (d.vertices.length >= 3 ? { ...d, closed: true } : d)),
    [setDraft],
  );
  const move = useCallback(
    (index: number, point: LngLat) =>
      setDraft((d) => ({ ...d, vertices: d.vertices.map((v, i) => (i === index ? point : v)) })),
    [setDraft],
  );
  const undo = useCallback(
    () =>
      setDraft((d) =>
        d.closed ? { ...d, closed: false } : { ...d, vertices: d.vertices.slice(0, -1) },
      ),
    [setDraft],
  );
  const clear = () => {
    setDraft({ vertices: [], closed: false });
    setDrawing(false);
  };
  const startDrawing = () => {
    setDrawing(true);
    mapHandle.current?.focus();
  };

  // Enter finishes the boundary from anywhere in the picker except the search box and buttons.
  const onPickerKey = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Enter' || !drawing || closed) return;
    const target = event.target as HTMLElement;
    if (target.closest('input, button, [role="option"], a, summary')) return;
    event.preventDefault();
    closeRing();
  };

  const measure =
    vertices.length >= 3
      ? checkRing(vertices)
      : { areaHa: 0, perimeterM: 0, ok: false as const, problem: undefined };
  const length = (m: number) => (units === 'imperial' ? `${Math.round(m * 3.28084)} ft` : formatLength(m));
  const measurement =
    vertices.length >= 3
      ? `${formatSiteArea(measure.areaHa, units)} · ${length(measure.perimeterM)} around`
      : '';

  const status = !drawing
    ? 'Find your site, then choose “Draw boundary”.'
    : !closed
      ? vertices.length < 3
        ? `Click each corner of your site (${vertices.length} placed). Click the first corner or press Enter to finish.`
        : `${measurement}. Click the first corner or press Enter to finish.`
      : check?.ok
        ? `${measurement}. Drag a corner to adjust.`
        : `${measurement}. ${check?.problem ?? ''}`;

  const canUse = closed && !!check?.ok && !busy;
  const disabledReason = !closed
    ? 'Draw your site boundary on the map first.'
    : check && !check.ok
      ? (check.problem ?? 'Fix the boundary first.')
      : undefined;

  const mapUnavailable = mapStatus === 'unsupported' || mapStatus === 'offline';

  return (
    <Dialog.Root open onOpenChange={(open) => (open ? undefined : onCancel())}>
      <Dialog.Portal>
        <Dialog.Overlay className="site-picker__overlay" />
        <Dialog.Content
          className="site-picker"
          data-testid="site-picker"
          aria-describedby="site-picker-status"
          onKeyDown={onPickerKey}
        >
          <header className="site-picker__header">
            <Dialog.Title className="site-picker__title">Find and draw your site</Dialog.Title>
            <Dialog.Close className="ds-icon-button" aria-label="Close the map">
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
                <path
                  d="M3.5 3.5l9 9m0-9l-9 9"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                />
              </svg>
            </Dialog.Close>
          </header>

          <div className="site-picker__find">
            <form className="site-picker__search" role="search" onSubmit={search}>
              <input
                className="ds-input"
                type="search"
                aria-label="Find a place or address"
                placeholder="Find a place or address, then press Enter"
                value={query}
                maxLength={200}
                autoComplete="off"
                enterKeyHint="search"
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'ArrowDown' && results?.length) {
                    e.preventDefault();
                    resultRefs.current[active]?.focus();
                  }
                }}
              />
            </form>
            <Button variant="quiet" size="sm" onClick={locate} disabled={locating}>
              Use my location
            </Button>
            <p className="site-picker__note" role="status">
              {searchNote}
            </p>
            {results?.length ? (
              <ul
                className="site-picker__results"
                role="listbox"
                aria-label="Places found"
                onKeyDown={onResultKey}
              >
                {results.map((place, i) => (
                  <li
                    key={`${place.lon},${place.lat},${i}`}
                    ref={(el) => {
                      resultRefs.current[i] = el;
                    }}
                    role="option"
                    aria-selected={i === active}
                    tabIndex={i === active ? 0 : -1}
                    className="site-picker__result"
                    onClick={() => goTo(place)}
                    onFocus={() => setActive(i)}
                  >
                    {place.name}
                  </li>
                ))}
              </ul>
            ) : null}
          </div>

          <div className="site-picker__map">
            {mapUnavailable ? (
              <p className="site-picker__unavailable" role="alert">
                {MAP_UNAVAILABLE[mapStatus]}
              </p>
            ) : (
              <DrawMap
                ref={mapHandle}
                vertices={vertices}
                closed={closed}
                drawing={drawing}
                onAdd={add}
                onCloseRing={closeRing}
                onMove={move}
                onUndo={undo}
                onFinish={closeRing}
                onStatus={setMapStatus}
              />
            )}
          </div>

          <footer className="site-picker__footer">
            <div className="site-picker__status">
              <p id="site-picker-status" role="status" className="site-picker__hint">
                {status}
              </p>
            </div>
            {error ? <ErrorNotice title="That boundary wasn't used." message={error} /> : null}
            <div className="site-picker__actions">
              {drawing ? (
                <>
                  <Button
                    variant="quiet"
                    size="sm"
                    onClick={undo}
                    disabled={vertices.length === 0}
                  >
                    Undo last point
                  </Button>
                  <Button variant="quiet" size="sm" onClick={clear}>
                    Clear
                  </Button>
                </>
              ) : (
                <Button onClick={startDrawing} disabled={mapStatus !== 'ready'}>
                  Draw boundary
                </Button>
              )}
              <PrimaryButton
                disabled={!canUse}
                busy={busy}
                aria-describedby="site-picker-status"
                title={disabledReason}
                onClick={() => onUse(toPolygon(vertices))}
              >
                {busy ? 'Adding your site…' : 'Use this site'}
              </PrimaryButton>
            </div>
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
