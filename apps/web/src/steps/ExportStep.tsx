import * as RadioGroup from '@radix-ui/react-radio-group';
import { useState } from 'react';
import { api, ApiError, type ExportBundle, type ExportFormat } from '@/api';
import type { StepProps } from '@/app/JourneyPage';
import { Button, Disclosure, ErrorNotice, PrimaryButton } from '@/design-system/components';
import { sendJourney, useJourney } from '@/journey/store';
import { useDisclosure } from '@/state/disclosure';
import { StepSurface } from './shared/StepSurface';
import { PRESETS, type PresetId } from './export/presets';
import { provisionalOf, useDataStatus } from '@/features/localData/queries';
import { ViolationsDrawer } from '@/features/violations/ViolationsDrawer';
import {
  baselineName,
  baselineRules,
  isExplore,
  notCheckedNeeds,
  notCheckedText,
  splitReport,
  uncheckedRules,
} from '@/features/violations/group';

const FORMAT_LABELS: Record<ExportFormat, string> = {
  '3dm': 'Rhino model (3DM)',
  ifc: 'BIM model (IFC)',
  dxf: 'CAD drawing (DXF)',
  gltf: 'Web 3D (glTF)',
  obj: 'Mesh (OBJ)',
  geojson: 'Map layers (GeoJSON)',
  pdf_book: 'Guideline book (PDF)',
  xlsx: 'Area schedule (XLSX)',
};

const mb = (bytes: number) => `${(bytes / 1_000_000).toFixed(1)} MB`;

function waitForExport(projectId: string, jobId: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const unsubscribe = api.subscribe(projectId, (event) => {
      if (event.job.id !== jobId) return;
      if (event.type === 'job.succeeded') {
        unsubscribe();
        const id = event.job.result_ids?.[0];
        if (id) resolve(id);
        else reject(new Error('no export'));
      } else if (event.type === 'job.failed') {
        unsubscribe();
        reject(new ApiError(event.problem, 500));
      }
    });
  });
}

async function saveFiles(bundle: ExportBundle) {
  for (const file of bundle.files) {
    const name = file.uri.split('/').pop() ?? `export.${file.format}`;
    const blob = await api.downloadExportFile(bundle.id, file.format);
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = name;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

/**
 * Step 5 — Export. Default (budget 4 + chrome): 3 format presets, "Share link", primary
 * "Download". One click: "Choose formats". A design that breaks a rule says so; the quiet
 * "Back to refine" slot then becomes "See which rules" (the broken rules grouped by clause, one
 * click), and that list ends with the way back to Refine — so the budget holds in both states.
 *
 * RFC-0018: the gate stays `constraint_report.passed` (in Explore mode only safety floors and the
 * designer's own limits count). An Explore design says calmly that it is not held to the code and
 * whether it goes beyond it; it is never presented as compliant with a code it goes beyond.
 */
export function ExportStep({ projectId }: StepProps) {
  const journey = useJourney(projectId);
  const variant = journey?.context.variant;
  const site = journey?.context.site ?? null;
  const [preset, setPreset] = useState<PresetId>('rhino');
  const [custom, setCustom] = useState<ExportFormat[]>([]);
  const [customOpen] = useDisclosure('export.formats');
  const [working, setWorking] = useState(false);
  const [bundle, setBundle] = useState<ExportBundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [shareStatus, setShareStatus] = useState('');
  const [rulesOpen, setRulesOpen] = useState(false);
  const dataStatus = useDataStatus(projectId);

  if (!variant) return null;

  const compliant = variant.constraint_report.passed;
  // RFC-0015: rules that could not be checked are said separately, never counted as broken
  const { broken: violations } = splitReport(variant.constraint_report);
  const unchecked = uncheckedRules(variant.constraint_report);
  // RFC-0018: the design's own mode (switching the project later never relabels it)
  const explore = isExplore(variant);
  const baseline = explore ? (variant.constraint_report.baseline ?? null) : null;
  const beyond = baselineRules(baseline).length;
  const broken = (n: number) =>
    explore
      ? `${n === 1 ? 'one' : n} of your limits or safety floors`
      : `${n} local rule${n === 1 ? '' : 's'}`;
  const backToRefine = () => sendJourney(projectId, { type: 'GO_TO', step: 'refine' });
  const useCustom = customOpen && custom.length > 0;
  const formats: ExportFormat[] = useCustom
    ? custom
    : [...(PRESETS.find((p) => p.id === preset)?.formats ?? PRESETS[0].formats)];

  const download = async (allowViolations = false) => {
    setWorking(true);
    setError(null);
    setBundle(null);
    try {
      const job = await api.createExport(projectId, variant.id, {
        formats,
        allow_violations: allowViolations,
      });
      const exportId = await waitForExport(projectId, job.id);
      const ready = await api.getExport(exportId);
      setBundle(ready);
      await saveFiles(ready);
    } catch (e) {
      setError(
        e instanceof ApiError
          ? e.problem.message
          : "The download couldn't be prepared. Try again in a moment.",
      );
    } finally {
      setWorking(false);
    }
  };

  const share = async () => {
    setShareStatus('Creating a link…');
    try {
      const link = await api.createShareLink(projectId);
      try {
        await navigator.clipboard.writeText(link.url);
        setShareStatus('Link copied. Anyone with it can view this design.');
      } catch {
        setShareStatus(`Anyone with this link can view the design: ${link.url}`);
      }
    } catch {
      setShareStatus("We couldn't create a link. Try again.");
    }
  };

  return (
    <StepSurface
      step="export"
      title="Take your design with you"
      lead="Pick where you'll open it next. Every download includes the guideline book's rules and sources."
      secondary={
        <>
          {compliant || violations.length === 0 ? (
            <Button variant="quiet" onClick={backToRefine}>
              Back to refine
            </Button>
          ) : (
            <Button variant="quiet" aria-haspopup="dialog" onClick={() => setRulesOpen(true)}>
              See which rules
            </Button>
          )}
          <Button variant="secondary" onClick={share}>
            Share link
          </Button>
        </>
      }
      primary={
        <PrimaryButton
          busy={working}
          disabled={!compliant || formats.length === 0}
          {...(!compliant
            ? {
                disabledReason:
                  violations.length > 0
                    ? explore
                      ? 'This design breaks one of your limits or a safety floor, so it cannot be downloaded as compliant.'
                      : 'This design breaks a local rule, so it cannot be downloaded as compliant.'
                    : 'This design was made before its rules could be checked. Generate it again.',
              }
            : {})}
          onClick={() => download(false)}
        >
          {working ? 'Preparing files…' : 'Download'}
        </PrimaryButton>
      }
    >
      <div className="export">
        {!compliant && violations.length > 0 ? (
          <ErrorNotice
            title={`This design breaks ${broken(violations.length)}.`}
            message="Fix it in Refine, or download it clearly labelled as not compliant."
          />
        ) : null}

        {baseline ? (
          <p className="provisional-note" data-testid="explore-baseline">
            {beyond > 0
              ? `Explore mode: not held to ${baselineName(baseline)}; this design goes beyond it on ${beyond} rule${beyond === 1 ? '' : 's'}. The files say so.`
              : `Explore mode: not held to ${baselineName(baseline)}; this design is within it. The files say so.`}
          </p>
        ) : null}

        {unchecked.length > 0 ? (
          <p className="provisional-note" data-testid="rules-not-checked">
            {`${notCheckedText(unchecked)}: they need ${notCheckedNeeds(unchecked)}. The files list them as not checked.`}
          </p>
        ) : null}

        {provisionalOf(dataStatus.data) ? (
          <p className="provisional-note">Includes a provisional-data notice</p>
        ) : null}

        {site && site.code_pack?.id === 'generic' ? (
          // Constitution V: a design without a statutory check never reads as code-checked.
          <p className="provisional-note" data-testid="no-statutory-check">
            No statutory check: the files say this design wasn't checked against local rules.
          </p>
        ) : null}

        <RadioGroup.Root
          className="preset-grid"
          value={useCustom ? '' : preset}
          onValueChange={(v) => {
            setPreset(v as PresetId);
            setCustom([]);
          }}
          aria-label="Where will you open it?"
        >
          {PRESETS.map((p) => (
            <RadioGroup.Item key={p.id} value={p.id} className="preset-card">
              <span className="preset-card__radio" aria-hidden="true">
                <RadioGroup.Indicator className="preset-card__dot" />
              </span>
              <span className="preset-card__title">{p.title}</span>
              <span className="preset-card__detail">{p.detail}</span>
            </RadioGroup.Item>
          ))}
        </RadioGroup.Root>

        <Disclosure id="export.formats" label="Choose formats">
          <fieldset className="format-list">
            <legend className="visually-hidden">Formats</legend>
            {(Object.keys(FORMAT_LABELS) as ExportFormat[]).map((f) => (
              <label key={f} className="format-option">
                <input
                  type="checkbox"
                  checked={useCustom ? custom.includes(f) : formats.includes(f)}
                  onChange={(e) => {
                    const base = useCustom ? custom : formats;
                    setCustom(
                      e.target.checked ? [...new Set([...base, f])] : base.filter((x) => x !== f),
                    );
                  }}
                />
                {FORMAT_LABELS[f]}
              </label>
            ))}
          </fieldset>
          {!compliant ? (
            <Button variant="secondary" onClick={() => download(true)} disabled={working}>
              Download with a “not compliant” label
            </Button>
          ) : null}
        </Disclosure>

        <p className="share-status" role="status" aria-live="polite">
          {shareStatus}
        </p>

        {error ? <ErrorNotice title="Download not ready." message={error} /> : null}

        {bundle ? (
          <div className="export-ready" role="status">
            <p className="export-ready__title">Your files are ready.</p>
            <ul className="export-ready__files">
              {bundle.files.map((f) => (
                <li key={f.uri}>
                  {f.uri.split('/').pop()} <span className="muted">· {mb(f.size_bytes)}</span>
                </li>
              ))}
            </ul>
            {bundle.simplifications.length ? (
              <p className="muted">Simplified: {bundle.simplifications.join(' ')}</p>
            ) : null}
          </div>
        ) : null}
      </div>
      <ViolationsDrawer
        open={rulesOpen && violations.length > 0}
        onOpenChange={setRulesOpen}
        violations={violations}
        onBackToRefine={backToRefine}
      />
    </StepSurface>
  );
}
