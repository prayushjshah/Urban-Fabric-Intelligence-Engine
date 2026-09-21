import type { DesignVariant, MultiPolygon, Polygon } from '@pingala/schema';
import { boundsOf, isPodium, originOf, toLocalRing } from './geometry';

/** 2D figure-ground plan used when WebGL is unavailable. */
export function PlanFallback({
  variant,
  boundary,
  stage,
  selectedId,
}: {
  variant: DesignVariant;
  boundary?: Polygon | MultiPolygon | null;
  stage: number;
  selectedId: string | null;
}) {
  const origin = originOf(variant, boundary);
  const blocks = variant.blocks.map((b) => toLocalRing(b.geometry.coordinates[0], origin));
  const b = boundsOf(blocks.flat());
  const pad = 30;
  const w = b.maxX - b.minX + pad * 2;
  const h = b.maxY - b.minY + pad * 2;
  const path = (ring: [number, number][]) =>
    ring.map(([x, y], i) => `${i ? 'L' : 'M'}${x - b.minX + pad},${b.maxY - y + pad}`).join(' ') +
    'Z';

  return (
    <svg
      className="plan-fallback"
      viewBox={`0 0 ${w} ${h}`}
      preserveAspectRatio="xMidYMid meet"
      aria-hidden="true"
    >
      {stage >= 1
        ? variant.network.edges.map((e) => (
            <polyline
              key={e.id}
              points={e.geometry.coordinates
                .map(([x, y]) => `${x - origin.x - b.minX + pad},${b.maxY - (y - origin.y) + pad}`)
                .join(' ')}
              fill="none"
              stroke="var(--color-road)"
              strokeWidth={e.row_width_m}
            />
          ))
        : null}
      {stage >= 2
        ? variant.open_spaces.map((o) => (
            <path
              key={o.id}
              d={path(toLocalRing(o.geometry.coordinates[0], origin))}
              fill="var(--color-open-space)"
            />
          ))
        : null}
      {stage >= 4
        ? // Podiums first so towers draw on top (footprints never overlap, RFC-0007).
          [...variant.buildings]
            .sort((a, b) => Number(isPodium(b)) - Number(isPodium(a)))
            .map((bl) => (
              <path
                key={bl.id}
                // every ring: courtyards and light wells (holes) stay open (RFC-0013)
                d={bl.footprint.coordinates.map((r) => path(toLocalRing(r, origin))).join(' ')}
                fillRule="evenodd"
                fill={
                  bl.id === selectedId
                    ? 'var(--color-accent)'
                    : isPodium(bl)
                      ? 'var(--color-road)'
                      : 'var(--color-massing)'
                }
                stroke="var(--color-border-strong)"
                strokeWidth={1}
              />
            ))
        : null}
    </svg>
  );
}
