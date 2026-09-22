import {
  MapLibreMap,
  setWorkerUrl,
  type GeoJSONSource,
  type StyleSpecification,
} from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url';
import { useEffect, useRef, useState } from 'react';
import type { ReviewAreaDetail, ReviewItem } from '@/api';
import { satellitePlaceholder } from '@/api/validation/fixtures';
import { needsDecision } from '@/api/validation/flags';
import { color } from '@/design-system/tokens';

setWorkerUrl(workerUrl);

export type Imagery = 'map' | 'satellite' | 'photos';

export interface ReviewMapProps {
  area: Pick<ReviewAreaDetail, 'area_version_id' | 'bbox' | 'boundary'>;
  items: ReviewItem[];
  selectedId: string | null;
  imagery: Imagery;
  onSelect: (id: string) => void;
}

const ITEM_LAYERS = ['items-fill', 'items-line'];

const UNSUPPORTED =
  "The map can't be shown on this device. Every item is in the list on the right.";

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

function featureCollection(items: ReviewItem[]) {
  return {
    type: 'FeatureCollection' as const,
    features: items
      .filter((item) => item.geometry.type !== 'Point')
      // The code layer covers the whole area: draw it as the boundary, not as a filled item.
      .filter((item) => item.layer !== 'code')
      .map((item) => ({
        type: 'Feature' as const,
        id: item.id,
        properties: {
          id: item.id,
          state: item.resolution
            ? item.resolution.action === 'reject'
              ? 'rejected'
              : 'resolved'
            : needsDecision(item)
              ? 'flagged'
              : 'plain',
          width:
            item.value.key === 'width_m' && typeof item.value.value === 'number'
              ? item.value.value
              : 6,
        },
        geometry: item.geometry,
      })),
  };
}

/**
 * The review map (MapLibre GL). No third-party tiles or imagery: the style is built from the
 * area's own GeoJSON, and "Satellite 10 m" is a locally drawn placeholder until the Data Hub serves
 * its Sentinel-2 overlay. The map mirrors the item list; every item is reachable from the list by
 * keyboard, so the canvas itself is not a tab stop (budget: one list, not a list and a map).
 */
export default function ReviewMap({ area, items, selectedId, imagery, onSelect }: ReviewMapProps) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const [ready, setReady] = useState(false);
  const [failed] = useState(() => !supportsWebGL());
  const onSelectRef = useRef(onSelect);
  useEffect(() => {
    onSelectRef.current = onSelect;
  }, [onSelect]);

  useEffect(() => {
    const el = container.current;
    if (!el || failed) return;
    const colors = {
      bg: cssVar('--color-scene', color.light.scene),
      road: cssVar('--color-road', color.light.road),
      massing: cssVar('--color-massing', color.light.massing),
      border: cssVar('--color-border-strong', color.light.borderStrong),
      accent: cssVar('--color-accent', color.light.accent),
      warning: cssVar('--color-warning', color.light.warning),
      success: cssVar('--color-success', color.light.success),
      danger: cssVar('--color-danger', color.light.danger),
    };
    const satellite = satellitePlaceholder(area.area_version_id);
    const [minLon, minLat, maxLon, maxLat] = area.bbox;
    const style: StyleSpecification = {
      version: 8,
      sources: {
        area: {
          type: 'geojson',
          data: { type: 'Feature', properties: {}, geometry: area.boundary },
        },
        items: { type: 'geojson', data: featureCollection([]) },
        ...(satellite
          ? {
              satellite: {
                type: 'image' as const,
                url: satellite,
                coordinates: [
                  [minLon, maxLat],
                  [maxLon, maxLat],
                  [maxLon, minLat],
                  [minLon, minLat],
                ] as [[number, number], [number, number], [number, number], [number, number]],
              },
            }
          : {}),
      },
      layers: [
        { id: 'background', type: 'background', paint: { 'background-color': colors.bg } },
        ...(satellite
          ? [
              {
                id: 'satellite',
                type: 'raster' as const,
                source: 'satellite',
                layout: { visibility: 'none' as const },
                paint: { 'raster-resampling': 'nearest' as const, 'raster-opacity': 0.9 },
              },
            ]
          : []),
        {
          id: 'area-outline',
          type: 'line',
          source: 'area',
          paint: { 'line-color': colors.border, 'line-width': 1.5, 'line-dasharray': [3, 2] },
        },
        {
          id: 'items-fill',
          type: 'fill',
          source: 'items',
          filter: ['==', ['geometry-type'], 'Polygon'],
          paint: {
            'fill-color': [
              'match',
              ['get', 'state'],
              'flagged',
              colors.warning,
              'resolved',
              colors.success,
              'rejected',
              colors.danger,
              colors.massing,
            ],
            'fill-opacity': ['match', ['get', 'state'], 'plain', 0.85, 0.45],
            'fill-outline-color': colors.border,
          },
        },
        {
          id: 'items-line',
          type: 'line',
          source: 'items',
          filter: ['==', ['geometry-type'], 'LineString'],
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: {
            'line-color': [
              'match',
              ['get', 'state'],
              'flagged',
              colors.warning,
              'resolved',
              colors.success,
              'rejected',
              colors.danger,
              colors.road,
            ],
            'line-width': [
              'interpolate',
              ['linear'],
              ['zoom'],
              14,
              2,
              18,
              ['*', ['get', 'width'], 1.2],
            ],
          },
        },
        {
          id: 'selected-line',
          type: 'line',
          source: 'items',
          filter: ['==', ['get', 'id'], ''],
          layout: { 'line-cap': 'round', 'line-join': 'round' },
          paint: { 'line-color': colors.accent, 'line-width': 4, 'line-opacity': 0.9 },
        },
      ],
    };

    let map: MapLibreMap;
    try {
      map = new MapLibreMap({
        container: el,
        style,
        bounds: [minLon, minLat, maxLon, maxLat],
        fitBoundsOptions: { padding: 24 },
        attributionControl: false,
        keyboard: false,
        dragRotate: false,
        pitchWithRotate: false,
        touchPitch: false,
        maxZoom: 19,
      });
    } catch {
      el.textContent = UNSUPPORTED;
      return;
    }
    mapRef.current = map;
    // Not a tab stop: the item list is the keyboard path.
    map.getCanvas().setAttribute('tabindex', '-1');
    map.on('load', () => setReady(true));
    map.on('error', () => undefined);
    map.on('click', (event) => {
      const hit = map.queryRenderedFeatures(event.point, { layers: ITEM_LAYERS })[0];
      const id = hit?.properties?.id;
      if (typeof id === 'string') onSelectRef.current(id);
    });
    for (const layer of ITEM_LAYERS) {
      map.on('mouseenter', layer, () => (map.getCanvas().style.cursor = 'pointer'));
      map.on('mouseleave', layer, () => (map.getCanvas().style.cursor = ''));
    }
    const observer = new ResizeObserver(() => map.resize());
    observer.observe(el);
    return () => {
      observer.disconnect();
      map.remove();
      mapRef.current = null;
      setReady(false);
    };
  }, [area.area_version_id, area.bbox, area.boundary, failed]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    (map.getSource('items') as GeoJSONSource | undefined)?.setData(featureCollection(items));
  }, [items, ready]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    map.setFilter('selected-line', ['==', ['get', 'id'], selectedId ?? '']);
  }, [selectedId, ready]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !map.getLayer('satellite')) return;
    map.setLayoutProperty('satellite', 'visibility', imagery === 'satellite' ? 'visible' : 'none');
  }, [imagery, ready]);

  if (failed) {
    return <p className="review-map__fallback">{UNSUPPORTED}</p>;
  }
  return <div ref={container} className="review-map" data-ready={ready || undefined} />;
}
