import {
  LngLatBounds,
  MapLibreMap,
  setWorkerUrl,
  type GeoJSONSource,
  type StyleSpecification,
} from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import { useEffect, useRef, useState } from 'react';
import type { PrecedentPlace } from '@/api';
import { color } from '@/design-system/tokens';
import { WORLD_LAND } from './world';

setWorkerUrl(workerUrl);

export interface ExploreMapProps {
  places: PrecedentPlace[];
  /** Ids to emphasise (search matches); null = no search, every dot at full strength. */
  highlighted: string[] | null;
  selectedId: string | null;
  onSelect: (id: string) => void;
  /** Changes whenever the view should re-fit (new filters or search). */
  fitKey: string;
}

const UNSUPPORTED =
  "The map can't be shown on this device. Every place is in the list — choose “Show as list”.";

function supportsWebGL(): boolean {
  try {
    const canvas = document.createElement('canvas');
    return !!(canvas.getContext('webgl2') ?? canvas.getContext('webgl'));
  } catch {
    return false;
  }
}

function cssVar(name: string, fallback: string): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function colors() {
  return {
    sea: cssVar('--color-surface-sunken', color.light.surfaceSunken),
    land: cssVar('--color-surface', color.light.surface),
    coast: cssVar('--color-border', color.light.border),
    accent: cssVar('--color-accent', color.light.accent),
    muted: cssVar('--color-text-muted', color.light.textMuted),
    ring: cssVar('--color-surface', color.light.surface),
  };
}

function featureCollection(
  places: PrecedentPlace[],
  highlighted: string[] | null,
  selectedId: string | null,
) {
  const lit = highlighted ? new Set(highlighted) : null;
  return {
    type: 'FeatureCollection' as const,
    features: places
      .filter((p) => p.center)
      .map((p) => ({
        type: 'Feature' as const,
        properties: {
          id: p.sample_id,
          status: p.data_status,
          lit: !lit || lit.has(p.sample_id) ? 1 : 0,
          selected: p.sample_id === selectedId ? 1 : 0,
        },
        geometry: { type: 'Point' as const, coordinates: p.center as [number, number] },
      })),
  };
}

function paint(map: MapLibreMap) {
  const c = colors();
  map.setPaintProperty('background', 'background-color', c.sea);
  map.setPaintProperty('land', 'fill-color', c.land);
  map.setPaintProperty('coast', 'line-color', c.coast);
  map.setPaintProperty('dots', 'circle-color', [
    'match',
    ['get', 'status'],
    'validated',
    c.accent,
    c.land,
  ]);
  map.setPaintProperty('dots', 'circle-stroke-color', [
    'match',
    ['get', 'status'],
    'validated',
    c.ring,
    c.muted,
  ]);
  map.setPaintProperty('dots-selected', 'circle-stroke-color', c.accent);
}

/** Watch light/dark changes (the theme preference or the device setting). */
function useThemeTick(): number {
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const bump = () => setTick((t) => t + 1);
    const observer = new MutationObserver(bump);
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme'],
    });
    const media = window.matchMedia?.('(prefers-color-scheme: dark)');
    media?.addEventListener?.('change', bump);
    return () => {
      observer.disconnect();
      media?.removeEventListener?.('change', bump);
    };
  }, []);
  return tick;
}

const reducedMotion = () =>
  window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

/**
 * The Explore cities world map (MapLibre GL): one quiet dot per library place — filled for
 * validated data, hollow for provisional — over a hand-drawn land sketch. No tiles, keys or
 * third-party requests. The canvas is not a tab stop: "Show as list" is the keyboard path.
 */
export default function ExploreMap({
  places,
  highlighted,
  selectedId,
  onSelect,
  fitKey,
}: ExploreMapProps) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  const [failed] = useState(() => !supportsWebGL());
  const onSelectRef = useRef(onSelect);
  const themeTick = useThemeTick();
  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    const el = container.current;
    if (!el || failed) return;
    const c = colors();
    const style: StyleSpecification = {
      version: 8,
      sources: {
        land: { type: 'geojson', data: WORLD_LAND },
        places: { type: 'geojson', data: featureCollection([], null, null) },
      },
      layers: [
        { id: 'background', type: 'background', paint: { 'background-color': c.sea } },
        { id: 'land', type: 'fill', source: 'land', paint: { 'fill-color': c.land } },
        {
          id: 'coast',
          type: 'line',
          source: 'land',
          paint: { 'line-color': c.coast, 'line-width': 1 },
        },
        {
          id: 'dots',
          type: 'circle',
          source: 'places',
          paint: {
            'circle-radius': ['interpolate', ['linear'], ['zoom'], 1, 4.5, 5, 6.5, 10, 9],
            'circle-color': ['match', ['get', 'status'], 'validated', c.accent, c.land],
            'circle-stroke-color': ['match', ['get', 'status'], 'validated', c.ring, c.muted],
            'circle-stroke-width': 1.75,
            'circle-opacity': ['case', ['==', ['get', 'lit'], 1], 1, 0.25],
            'circle-stroke-opacity': ['case', ['==', ['get', 'lit'], 1], 1, 0.3],
          },
        },
        {
          id: 'dots-selected',
          type: 'circle',
          source: 'places',
          filter: ['==', ['get', 'selected'], 1],
          paint: {
            'circle-radius': ['interpolate', ['linear'], ['zoom'], 1, 9, 5, 11, 10, 14],
            'circle-color': 'rgba(0,0,0,0)',
            'circle-stroke-color': c.accent,
            'circle-stroke-width': 2.5,
          },
        },
      ],
    };

    let map: MapLibreMap;
    try {
      map = new MapLibreMap({
        container: el,
        style,
        center: [20, 25],
        zoom: 1.1,
        minZoom: 0.6,
        maxZoom: 11,
        renderWorldCopies: false,
        attributionControl: false,
        keyboard: false,
        dragRotate: false,
        pitchWithRotate: false,
        touchPitch: false,
      });
    } catch {
      el.textContent = UNSUPPORTED;
      return;
    }
    mapRef.current = map;
    map.getCanvas().setAttribute('tabindex', '-1');
    map.getCanvas().setAttribute('aria-label', 'World map of library places');
    map.on('load', () => setReady(true));
    map.on('error', (e) => {
      if (import.meta.env.DEV) console.warn('[explore map]', e.error?.message ?? e);
    });
    map.on('click', (event) => {
      const { x, y } = event.point;
      const hit = map.queryRenderedFeatures(
        [
          [x - 6, y - 6],
          [x + 6, y + 6],
        ],
        { layers: ['dots'] },
      )[0];
      const id = hit?.properties?.id;
      if (typeof id === 'string') onSelectRef.current(id);
    });
    map.on('mouseenter', 'dots', () => (map.getCanvas().style.cursor = 'pointer'));
    map.on('mouseleave', 'dots', () => (map.getCanvas().style.cursor = ''));
    const observer = new ResizeObserver(() => map.resize());
    observer.observe(el);
    return () => {
      observer.disconnect();
      map.remove();
      mapRef.current = null;
      setReady(false);
    };
  }, [failed]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    (map.getSource('places') as GeoJSONSource | undefined)?.setData(
      featureCollection(places, highlighted, selectedId),
    );
  }, [places, highlighted, selectedId, ready]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || themeTick === 0) return;
    paint(map);
  }, [themeTick, ready]);

  // Re-fit when the filters or the search change (not when a dot is picked).
  const fitRef = useRef({ places, highlighted });
  useEffect(() => {
    fitRef.current = { places, highlighted };
  }, [places, highlighted]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const { places: all, highlighted: lit } = fitRef.current;
    const ids = lit ? new Set(lit) : null;
    const points = all
      .filter((p) => p.center && (!ids || ids.has(p.sample_id)))
      .map((p) => p.center as [number, number]);
    const duration = reducedMotion() ? 0 : 400;
    if (points.length === 0) return;
    if (points.length === 1) {
      map.easeTo({ center: points[0], zoom: Math.max(map.getZoom(), 4), duration });
      return;
    }
    const bounds = points.reduce((b, p) => b.extend(p), new LngLatBounds(points[0], points[0]));
    map.fitBounds(bounds, { padding: 72, maxZoom: 5, duration });
  }, [fitKey, ready]);

  if (failed) {
    return <p className="explore-map__fallback">{UNSUPPORTED}</p>;
  }
  return <div ref={container} className="explore-map" data-ready={ready || undefined} />;
}
