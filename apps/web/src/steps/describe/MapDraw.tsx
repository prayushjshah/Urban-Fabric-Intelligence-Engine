import { useState, type MouseEvent } from 'react';
import type { Polygon } from '@pingala/schema';
import { Button } from '@/design-system/components';
import { MAP_SIZE, toPolygon } from './boundary';

const EXAMPLE: [number, number][] = [
  [50, 100],
  [450, 100],
  [450, 400],
  [50, 400],
];

/**
 * Placeholder map for drawing a site boundary: click to place corners. A real basemap (MapLibre)
 * replaces the grid later; the output is the same Polygon the API accepts.
 */
export function MapDraw({
  busy,
  onDone,
  onCancel,
}: {
  busy: boolean;
  onDone: (polygon: Polygon) => void;
  onCancel: () => void;
}) {
  const [points, setPoints] = useState<[number, number][]>([]);

  const add = (event: MouseEvent<SVGSVGElement>) => {
    const svg = event.currentTarget;
    const rect = svg.getBoundingClientRect();
    const x = ((event.clientX - rect.left) / rect.width) * MAP_SIZE;
    const y = ((event.clientY - rect.top) / rect.height) * MAP_SIZE;
    setPoints((p) => [...p, [Math.round(x), Math.round(y)]]);
  };

  return (
    <div className="map-draw">
      <p className="map-draw__hint" id="map-hint">
        Click the map to place each corner of your site. Place at least three.
      </p>
      {/* Pointer-only drawing surface; the keyboard path is "Use an example site". */}
      <svg
        className="map-draw__canvas"
        viewBox={`0 0 ${MAP_SIZE} ${MAP_SIZE}`}
        role="img"
        aria-label={`Map. ${points.length} corner${points.length === 1 ? '' : 's'} placed.`}
        onClick={add}
      >
        <defs>
          <pattern id="map-grid" width="25" height="25" patternUnits="userSpaceOnUse">
            <path d="M25 0H0V25" fill="none" stroke="var(--color-border)" strokeWidth="1" />
          </pattern>
        </defs>
        <rect width={MAP_SIZE} height={MAP_SIZE} fill="var(--color-surface-sunken)" />
        <rect width={MAP_SIZE} height={MAP_SIZE} fill="url(#map-grid)" />
        <path d="M0 90 L500 92" stroke="var(--color-road)" strokeWidth="14" />
        <path
          d="M260 0 C 250 200, 300 320, 280 500"
          stroke="var(--color-road)"
          strokeWidth="8"
          fill="none"
        />
        {points.length > 1 ? (
          <polygon
            points={points.map((p) => p.join(',')).join(' ')}
            fill="var(--color-accent-soft)"
            fillOpacity={0.7}
            stroke="var(--color-accent)"
            strokeWidth="2"
          />
        ) : null}
        {points.map(([x, y], i) => (
          <circle key={i} cx={x} cy={y} r="6" fill="var(--color-accent)" />
        ))}
      </svg>
      <div className="map-draw__actions">
        <Button variant="quiet" size="sm" onClick={onCancel}>
          Cancel
        </Button>
        <Button
          variant="quiet"
          size="sm"
          onClick={() => setPoints([])}
          disabled={points.length === 0}
        >
          Clear
        </Button>
        <Button size="sm" onClick={() => onDone(toPolygon(EXAMPLE))} disabled={busy}>
          Use an example site
        </Button>
        <Button
          size="sm"
          onClick={() => onDone(toPolygon(points))}
          disabled={points.length < 3 || busy}
        >
          Use this boundary
        </Button>
      </div>
    </div>
  );
}
