import type { PlanPreview as Preview } from '@/api';
import { pathData } from './plan';

const whole = new Intl.NumberFormat('en', { maximumFractionDigits: 0 });

/** A small plan of the place: streets as lines, buildings as filled footprints. */
export function PlanPreview({ preview }: { preview: Preview }) {
  const [w, h] = preview.size_m;
  const width = Math.max(1, w);
  const height = Math.max(1, h);
  const label =
    `Plan of streets and buildings, about ${whole.format(width)} by ${whole.format(height)} m` +
    (preview.truncated ? ' (the smallest buildings are left out)' : '');
  return (
    <svg
      className="plan-preview"
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="xMidYMid meet"
      role="img"
      aria-label={label}
    >
      <rect width={width} height={height} className="plan-preview__ground" />
      <path
        d={pathData(preview.streets, height, false)}
        className="plan-preview__streets"
        vectorEffect="non-scaling-stroke"
      />
      <path d={pathData(preview.buildings, height, true)} className="plan-preview__buildings" />
    </svg>
  );
}
