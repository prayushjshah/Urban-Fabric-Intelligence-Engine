function hash(seed: string): number {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i++) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function rng(seed: string) {
  let s = hash(seed) || 1;
  return () => {
    s ^= s << 13;
    s ^= s >>> 17;
    s ^= s << 5;
    return ((s >>> 0) % 10_000) / 10_000;
  };
}

/**
 * Procedural figure-ground thumbnail (decorative). Stands in for fabric imagery until the
 * precedent library serves real tiles. `grain` 0 = fine/organic, 1 = coarse/regular.
 */
export function FabricThumb({
  seed,
  grain = 0.4,
  className,
}: {
  seed: string;
  grain?: number;
  className?: string;
}) {
  const rand = rng(seed);
  const size = 120;
  const cells = Math.round(4 + (1 - grain) * 4);
  const cell = size / cells;
  const rects: { x: number; y: number; w: number; h: number; open: boolean }[] = [];
  for (let i = 0; i < cells; i++) {
    for (let j = 0; j < cells; j++) {
      const jitter = (1 - grain) * cell * 0.35;
      const street = 2 + rand() * 3;
      rects.push({
        x: i * cell + street / 2 + (rand() - 0.5) * jitter * 0.4,
        y: j * cell + street / 2 + (rand() - 0.5) * jitter * 0.4,
        w: cell - street - rand() * jitter * 0.6,
        h: cell - street - rand() * jitter * 0.6,
        open: rand() < 0.08,
      });
    }
  }
  return (
    <svg
      className={['fabric-thumb', className].filter(Boolean).join(' ')}
      viewBox={`0 0 ${size} ${size}`}
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
      focusable="false"
    >
      <rect width={size} height={size} fill="var(--color-surface-sunken)" />
      {rects.map((r, i) => (
        <rect
          key={i}
          x={r.x}
          y={r.y}
          width={Math.max(2, r.w)}
          height={Math.max(2, r.h)}
          rx={0.6}
          fill={r.open ? 'var(--color-open-space)' : 'var(--color-border-strong)'}
        />
      ))}
    </svg>
  );
}
