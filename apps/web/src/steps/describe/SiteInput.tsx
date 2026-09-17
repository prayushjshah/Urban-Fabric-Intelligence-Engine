import { useRef, useState, type DragEvent, type ReactNode } from 'react';
import type { SiteContext } from '@pingala/schema';
import { Button } from '@/design-system/components';
import { usePreferences } from '@/state/preferences';
import { formatSiteArea } from '../shared/labels';
import { ACCEPTED_EXTENSIONS } from './boundary';

/** Site drop zone: one focusable zone (click or drop) plus a quiet "or draw on map" link. */
export function SiteDropZone({
  busy,
  onFile,
  onDraw,
}: {
  busy: boolean;
  onFile: (file: File) => void;
  onDraw: () => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);

  const onDrop = (event: DragEvent<HTMLElement>) => {
    event.preventDefault();
    setDragging(false);
    const file = event.dataTransfer.files[0];
    if (file) onFile(file);
  };

  return (
    <div className="site-input">
      <button
        type="button"
        className={`dropzone${dragging ? ' is-dragging' : ''}`}
        aria-busy={busy || undefined}
        aria-describedby="dropzone-formats"
        onClick={() => input.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
      >
        <svg
          width="28"
          height="28"
          viewBox="0 0 28 28"
          aria-hidden="true"
          className="dropzone__icon"
        >
          <path
            d="M4 20l6-12 5 8 3-4 6 8z"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinejoin="round"
          />
        </svg>
        <span className="dropzone__title">
          {busy ? 'Reading your site…' : 'Drop your site boundary here, or choose a file'}
        </span>
        <span id="dropzone-formats" className="dropzone__hint">
          DXF, DWG, 3DM, KML or GeoJSON
        </span>
      </button>
      <input
        ref={input}
        type="file"
        hidden
        accept={ACCEPTED_EXTENSIONS.join(',')}
        onChange={(e) => {
          const file = e.currentTarget.files?.[0];
          if (file) onFile(file);
          e.currentTarget.value = '';
        }}
        data-testid="site-file-input"
      />
      <p className="site-input__alt">
        <Button variant="quiet" size="sm" onClick={onDraw}>
          or draw on map
        </Button>
      </p>
    </div>
  );
}

function Outline({ site }: { site: SiteContext }) {
  const ring =
    site.boundary.type === 'Polygon'
      ? site.boundary.coordinates[0]
      : site.boundary.coordinates[0]?.[0];
  if (!ring) return null;
  const xs = ring.map((p) => p[0]);
  const ys = ring.map((p) => p[1]);
  const minX = Math.min(...xs);
  const maxX = Math.max(...xs);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const span = Math.max(maxX - minX, maxY - minY) || 1;
  const pts = ring
    .map(([x, y]) => `${((x - minX) / span) * 80 + 10},${((maxY - y) / span) * 80 + 10}`)
    .join(' ');
  return (
    <svg viewBox="0 0 100 100" className="site-preview__outline" aria-hidden="true">
      <defs>
        <pattern id="site-grid" width="10" height="10" patternUnits="userSpaceOnUse">
          <path d="M10 0H0V10" fill="none" stroke="var(--color-border)" strokeWidth="0.5" />
        </pattern>
      </defs>
      <rect width="100" height="100" fill="url(#site-grid)" />
      <polygon
        points={pts}
        fill="var(--color-accent-soft)"
        stroke="var(--color-accent)"
        strokeWidth="1.5"
      />
    </svg>
  );
}

/**
 * Inline site confirmation. "Looks right" / "Adjust" only appear when the boundary was repaired
 * (ui-disclosure.md, Step 1). The building rules (`rules`) appear once the boundary is accepted, so
 * the designer settles one thing at a time.
 */
export function SitePreview({
  site,
  acknowledged,
  onAcknowledge,
  onReplace,
  rules,
  status,
}: {
  site: SiteContext;
  acknowledged: boolean;
  onAcknowledge: () => void;
  onReplace: () => void;
  rules?: ReactNode;
  /** Local data status chip, quietly under the site line (feature 002). */
  status?: ReactNode;
}) {
  const units = usePreferences((s) => s.units);
  const needsCheck = site.repairs.length > 0 && !acknowledged && !site.confirmed_by_user;
  const widest = [...site.context.adjacent_roads].sort((a, b) => b.width_m - a.width_m)[0];
  const road = widest
    ? widest.name
      ? `along ${widest.name}`
      : `${Math.round(widest.width_m)} m road alongside`
    : null;
  return (
    <div className="site-preview" role="group" aria-label="Your site">
      <Outline site={site} />
      <div className="site-preview__body">
        <p className="site-preview__title">
          Site · {formatSiteArea(site.area_ha, units)}
          {road ? <span className="muted"> · {road}</span> : null}
        </p>
        {status}
        {needsCheck ? (
          <>
            <p className="site-preview__note">
              We tidied the boundary:{' '}
              {site.repairs.map((r) => r.description.replace(/\.$/, '')).join('; ')}.
            </p>
            <div className="site-preview__actions">
              <Button size="sm" onClick={onAcknowledge}>
                Looks right
              </Button>
              <Button size="sm" variant="quiet" onClick={onReplace}>
                Adjust
              </Button>
            </div>
          </>
        ) : (
          <>
            {rules}
            <div className="site-preview__actions">
              <Button size="sm" variant="quiet" onClick={onReplace}>
                Replace site
              </Button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
