import { useId, useState } from 'react';
import type { DataStatus, LocalDataLayer, LocalDataStatusKind } from '@/api';
import { useDataStatus } from '@/features/localData/queries';
import '@/features/notices/notices.css';

const CHIP_LABELS: Record<Exclude<LocalDataStatusKind, 'none'>, string> = {
  collecting: 'Getting local data…',
  provisional: 'Local data validated for use',
  verified: 'Verified local data',
  returned_to_review: 'Local data returned to review',
};

const EXPLANATIONS: Record<Exclude<LocalDataStatusKind, 'none'>, string> = {
  collecting:
    "We're fetching streets, buildings and land use around your site. You can keep working.",
  // Owner attestation, 2026-09-25 (docs/data/validation-attestation.md): the collected datasets
  // are validated for use. That is a recorded decision, not a per-item review in our own workflow,
  // and the wording says both. Source and date stay one click away.
  provisional:
    'Validated for use, not through our two-person review. You can design with it; every result says where its data came from.',
  verified: 'Checked by a professional.',
  returned_to_review:
    'A reviewer found a problem and it is being fixed. Until then results say so.',
};

const LAYER_WORDS: Record<LocalDataLayer['status'], string> = {
  verified: 'Checked by a professional',
  provisional: 'Validated for use; designs say where it came from',
  collecting: 'Still arriving',
  missing: 'Not available here yet; add your own if you know it',
};

const TONES: Record<Exclude<LocalDataStatusKind, 'none'>, string> = {
  collecting: 'neutral',
  provisional: 'warning',
  verified: 'accent',
  returned_to_review: 'warning',
};

/** Pure view, so the chip can be shown for any status (tests, other surfaces). */
export function LocalDataChip({ data }: { data: DataStatus }) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  if (data.status === 'none') return null;
  const label = CHIP_LABELS[data.status];
  const progress = data.collection ? Math.round(data.collection.progress * 100) : null;

  return (
    <div className="local-data">
      <button
        type="button"
        className={`ds-chip ds-chip--${TONES[data.status]} local-data__chip`}
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen(!open)}
      >
        {label}
      </button>
      {data.status === 'collecting' ? (
        <div
          className="local-data__progress"
          role="progressbar"
          aria-label="Getting local data"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={progress ?? 0}
          aria-valuetext={data.collection?.label ?? 'Getting local data'}
        >
          <span style={{ width: `${progress ?? 5}%` }} />
        </div>
      ) : null}
      <div id={panelId} className="local-data__panel" hidden={!open}>
        {open ? (
          <>
            <p className="local-data__explain">{EXPLANATIONS[data.status]}</p>
            <ul className="local-data__layers">
              {data.layers.map((layer) => (
                <li key={layer.layer} className={`local-data__layer is-${layer.status}`}>
                  <span className="local-data__layer-name">{layer.label}</span>
                  <span className="local-data__layer-status">{LAYER_WORDS[layer.status]}</span>
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </div>
    </div>
  );
}

/**
 * Local data status under the site line (contracts/ui-validation.md §A). Default: one quiet chip
 * (at most one control). One click: which layers are ready, provisional or missing, in plain words.
 * Designers never see validation machinery.
 */
export function LocalDataStatus({ projectId }: { projectId: string }) {
  const status = useDataStatus(projectId);
  if (!status.data || status.data.status === 'none') return null;
  return <LocalDataChip data={status.data} />;
}
