import {
  MapLibreMap,
  setWorkerUrl,
  type GeoJSONSource,
  type MapMouseEvent,
  type MapTouchEvent,
} from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import { useEffect, useRef, useState, type Ref } from 'react';
import { color } from '@/design-system/tokens';
import type { LngLat } from './geo';

setWorkerUrl(workerUrl);

/**
 * Open basemap: OpenFreeMap "Liberty" vector style (no key, no cookies, commercial use allowed;
 * terms in docs/data-sources.md). Tests and self-hosting point `VITE_BASEMAP_STYLE_URL` elsewhere.
 */
const BASEMAP_STYLE_URL =
  (import.meta.env.VITE_BASEMAP_STYLE_URL as string | undefined) ||
  'https://tiles.openfreemap.org/styles/liberty';

/** Where the picker opens before the designer searches: India, the first markets. */
const START = { center: [78.9, 21.5] as LngLat, zoom: 4 };
/** Pixels within which a click or drag grabs a corner. */
const GRAB_PX = 10;

export interface DrawMapHandle {
  /** Show a place: its extent when known, else a street-level view around the point. */
  show(center: LngLat, bbox?: [number, number, number, number] | null): void;
  focus(): void;
}

export interface DrawMapProps {
  vertices: LngLat[];
  closed: boolean;
  /** Clicks add corners (drawing mode). */
  drawing: boolean;
  onAdd: (point: LngLat) => void;
  onCloseRing: () => void;
  onMove: (index: number, point: LngLat) => void;
  onUndo: () => void;
  onFinish: () => void;
  onStatus: (status: 'ready' | 'unsupported' | 'offline') => void;
  ref?: Ref<DrawMapHandle>;
}

function supportsWebGL(): boolean {
  try {
    const canvas = document.createElement('canvas');
    return !!(canvas.getContext('webgl2') ?? canvas.getContext('webgl'));
  } catch {
    return false;
  }
}

/**
 * The open basemap is a light map in both themes, so the drawing uses the light-theme tokens:
 * the dark-mode primary (Sea Breeze) is under 2:1 on the light map, Amalfi Tile is over 5:1.
 */
const DRAW = { line: color.light.accent, corner: color.light.surface } as const;

const reducedMotion = () =>
  window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

type DraftFeature = {
  type: 'Feature';
  properties: Record<string, string | number>;
  geometry:
    | { type: 'Polygon'; coordinates: LngLat[][] }
    | { type: 'LineString'; coordinates: LngLat[] }
    | { type: 'Point'; coordinates: LngLat };
};

function draftData(vertices: LngLat[], closed: boolean) {
  const features: DraftFeature[] = [];
  if (vertices.length >= 3) {
    features.push({
      type: 'Feature',
      properties: { kind: 'area', closed: closed ? 1 : 0 },
      geometry: { type: 'Polygon', coordinates: [[...vertices, vertices[0] as LngLat]] },
    });
  }
  if (vertices.length >= 2) {
    features.push({
      type: 'Feature',
      properties: { kind: 'edge' },
      geometry: {
        type: 'LineString',
        coordinates: closed ? [...vertices, vertices[0] as LngLat] : vertices,
      },
    });
  }
  vertices.forEach((v, i) =>
    features.push({
      type: 'Feature',
      properties: { kind: 'corner', first: i === 0 ? 1 : 0 },
      geometry: { type: 'Point', coordinates: v },
    }),
  );
  return { type: 'FeatureCollection' as const, features };
}

/**
 * The drawing map of the site picker (MapLibre GL over an open vector basemap). A minimal
 * drawing tool, no plugin: click to add corners, click the first corner (or Enter) to close,
 * drag a corner to move it. Keyboard: the canvas is one tab stop — arrows pan, +/- zoom, Space
 * adds a corner at the centre cross-hair, Enter closes, Backspace removes the last corner.
 */
export default function DrawMap({
  vertices,
  closed,
  drawing,
  onAdd,
  onCloseRing,
  onMove,
  onUndo,
  onFinish,
  onStatus,
  ref,
}: DrawMapProps) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  const [unsupported] = useState(() => !supportsWebGL());
  // Latest props for the map's event handlers (registered once).
  const live = useRef({ vertices, closed, drawing, onAdd, onCloseRing, onMove, onUndo, onFinish });
  useEffect(() => {
    live.current = { vertices, closed, drawing, onAdd, onCloseRing, onMove, onUndo, onFinish };
  });
  const statusRef = useRef(onStatus);
  useEffect(() => {
    statusRef.current = onStatus;
  }, [onStatus]);

  useEffect(() => {
    if (unsupported) statusRef.current('unsupported');
  }, [unsupported]);

  useEffect(() => {
    const el = container.current;
    if (!el || unsupported) return;
    let map: MapLibreMap;
    try {
      map = new MapLibreMap({
        container: el,
        style: BASEMAP_STYLE_URL,
        center: START.center,
        zoom: START.zoom,
        maxZoom: 19,
        dragRotate: false,
        pitchWithRotate: false,
        touchPitch: false,
        // The provider's attribution is legally required: MapLibre's standard control, not
        // collapsed while it fits (it compacts itself on narrow screens).
        attributionControl: { compact: false },
      });
    } catch {
      statusRef.current('unsupported');
      return;
    }
    mapRef.current = map;
    map.touchZoomRotate.disableRotation();
    const canvas = map.getCanvas();
    canvas.setAttribute(
      'aria-label',
      'Map. Arrow keys move it, plus and minus zoom. While drawing: Space adds a corner at the centre, Enter finishes, Backspace removes the last corner.',
    );
    canvas.setAttribute('aria-describedby', 'site-picker-status');

    let loaded = false;
    map.on('load', () => {
      loaded = true;
      map.addSource('site-draft', { type: 'geojson', data: draftData([], false) });
      const accent = DRAW.line;
      map.addLayer({
        id: 'draft-fill',
        type: 'fill',
        source: 'site-draft',
        filter: ['==', ['get', 'kind'], 'area'],
        paint: {
          'fill-color': accent,
          'fill-opacity': ['case', ['==', ['get', 'closed'], 1], 0.22, 0.1],
        },
      });
      map.addLayer({
        id: 'draft-edge',
        type: 'line',
        source: 'site-draft',
        filter: ['==', ['get', 'kind'], 'edge'],
        paint: { 'line-color': accent, 'line-width': 2.5 },
      });
      map.addLayer({
        id: 'draft-corner',
        type: 'circle',
        source: 'site-draft',
        filter: ['==', ['get', 'kind'], 'corner'],
        paint: {
          'circle-radius': ['case', ['==', ['get', 'first'], 1], 7, 5.5],
          'circle-color': DRAW.corner,
          'circle-stroke-color': accent,
          'circle-stroke-width': 2.5,
        },
      });
      setReady(true);
      statusRef.current('ready');
    });
    map.on('error', (e) => {
      if (import.meta.env.DEV) console.warn('[site map]', e.error?.message ?? e);
      // The basemap style couldn't load (offline, blocked): say so instead of a blank map.
      if (!loaded && !map.isStyleLoaded()) statusRef.current('offline');
    });

    const nearest = (point: { x: number; y: number }): number => {
      let best = -1;
      let bestD = GRAB_PX;
      live.current.vertices.forEach((v, i) => {
        const p = map.project(v);
        const d = Math.hypot(p.x - point.x, p.y - point.y);
        if (d <= bestD) {
          best = i;
          bestD = d;
        }
      });
      return best;
    };

    let dragging = -1;
    let dragged = false;
    const startDrag = (e: MapMouseEvent | MapTouchEvent) => {
      if (e.type === 'touchstart' && (e as MapTouchEvent).points.length !== 1) return;
      const index = nearest(e.point);
      if (index < 0) return;
      // First corner while drawing: a click there closes the ring (handled on click).
      if (index === 0 && !live.current.closed && live.current.drawing) return;
      e.preventDefault(); // no map pan while a corner moves
      dragging = index;
      dragged = false;
      canvas.style.cursor = 'grabbing';
    };
    const moveDrag = (e: MapMouseEvent | MapTouchEvent) => {
      if (dragging < 0) {
        if (e.type === 'mousemove') {
          canvas.style.cursor =
            nearest(e.point) >= 0 ? 'grab' : live.current.drawing ? 'crosshair' : '';
        }
        return;
      }
      dragged = true;
      live.current.onMove(dragging, [e.lngLat.lng, e.lngLat.lat]);
    };
    const endDrag = () => {
      if (dragging < 0) return;
      dragging = -1;
      canvas.style.cursor = live.current.drawing ? 'crosshair' : '';
    };
    map.on('mousedown', startDrag);
    map.on('touchstart', startDrag);
    map.on('mousemove', moveDrag);
    map.on('touchmove', moveDrag);
    map.on('mouseup', endDrag);
    map.on('touchend', endDrag);

    map.on('click', (e) => {
      if (dragged) {
        dragged = false;
        return;
      }
      const state = live.current;
      if (!state.drawing || state.closed) return;
      if (state.vertices.length >= 3 && nearest(e.point) === 0) {
        state.onCloseRing();
        return;
      }
      state.onAdd([e.lngLat.lng, e.lngLat.lat]);
    });

    const onKey = (event: KeyboardEvent) => {
      const state = live.current;
      if (!state.drawing) return;
      if (event.key === ' ' && !state.closed) {
        event.preventDefault();
        const c = map.getCenter();
        state.onAdd([c.lng, c.lat]);
      } else if (event.key === 'Enter') {
        event.preventDefault();
        state.onFinish();
      } else if (event.key === 'Backspace') {
        event.preventDefault();
        state.onUndo();
      }
    };
    canvas.addEventListener('keydown', onKey);

    const observer = new ResizeObserver(() => map.resize());
    observer.observe(el);
    return () => {
      observer.disconnect();
      canvas.removeEventListener('keydown', onKey);
      map.remove();
      mapRef.current = null;
      setReady(false);
    };
  }, [unsupported]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    (map.getSource('site-draft') as GeoJSONSource | undefined)?.setData(
      draftData(vertices, closed),
    );
  }, [vertices, closed, ready]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.doubleClickZoom[drawing ? 'disable' : 'enable']();
    map.getCanvas().style.cursor = drawing ? 'crosshair' : '';
  }, [drawing, ready]);

  useEffect(() => {
    if (!ref) return;
    const handle: DrawMapHandle = {
      show(center, bbox) {
        const map = mapRef.current;
        if (!map) return;
        const animate = !reducedMotion();
        if (bbox) {
          map.fitBounds(
            [
              [bbox[0], bbox[1]],
              [bbox[2], bbox[3]],
            ],
            { padding: 48, maxZoom: 17, animate },
          );
        } else {
          map.jumpTo({ center });
          map.easeTo({ center, zoom: 16, animate });
        }
      },
      focus() {
        mapRef.current?.getCanvas().focus();
      },
    };
    if (typeof ref === 'function') {
      ref(handle);
      return () => {
        ref(null);
      };
    }
    ref.current = handle;
    return () => {
      ref.current = null;
    };
  }, [ref]);

  return (
    <div className="site-map" data-ready={ready || undefined}>
      <div ref={container} className="site-map__canvas" />
      {drawing && !closed ? <span className="site-map__crosshair" aria-hidden="true" /> : null}
    </div>
  );
}
