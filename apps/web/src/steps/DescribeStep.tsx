import { useQueryClient } from '@tanstack/react-query';
import { lazy, Suspense, useEffect, useState } from 'react';
import { api, ApiError, type UserLimits } from '@/api';
import { fixtures } from '@/api/fixtures';
import { localDataKeys } from '@/features/localData/queries';
import type { StepProps } from '@/app/JourneyPage';
import { projectKeys } from '@/app/queries';
import { Chip, Disclosure, ErrorNotice, PrimaryButton, TextArea } from '@/design-system/components';
import { canReadBrief } from '@/journey/machine';
import {
  constraintsRequest,
  effectiveInputs,
  effectivePack,
  getSiteRules,
  siteRulesStore,
} from '@/journey/siteRules';
import { referencesStore, useReferences } from '@/journey/references';
import { sendJourney, useJourney } from '@/journey/store';
import { LocalDataStatus } from './describe/LocalDataStatus';
import { EXAMPLE_BRIEFS, isAcceptedFile, roadsFromFile } from './describe/boundary';
import { SiteDropZone, SitePreview } from './describe/SiteInput';
import { SiteRules } from './describe/SiteRules';
import { suggestionsQuery } from './describe/siteRulesQueries';
import { usePrefersReducedMotion } from '@/viewer/useSceneColors';
import { StepSurface } from './shared/StepSurface';

// The map (MapLibre + basemap) loads only when the designer opens it.
const MapSitePicker = lazy(() => import('@/features/sitePicker/MapSitePicker'));

const errorText = (error: unknown, fallback: string) =>
  error instanceof ApiError ? error.problem.message : fallback;

interface Limits {
  fsi: string;
  height: string;
  setback: string;
}

function toUserLimits(limits: Limits): UserLimits | undefined {
  const out: UserLimits = {};
  const n = (v: string) => (v.trim() === '' ? undefined : Number(v));
  const fsi = n(limits.fsi);
  const height = n(limits.height);
  const setback = n(limits.setback);
  if (fsi !== undefined && Number.isFinite(fsi)) out.fsi_max = fsi;
  if (height !== undefined && Number.isFinite(height)) out.height_max_m = height;
  if (setback !== undefined && Number.isFinite(setback)) out.setback_front_m = setback;
  return Object.keys(out).length ? out : undefined;
}

/**
 * Step 1 — Describe. Default (budget 4 + chrome): brief box, site drop zone, "or draw on map",
 * primary "Read my brief". One click: add limits and references.
 */
export function DescribeStep({ projectId }: StepProps) {
  const journey = useJourney(projectId);
  const ctx = journey?.context;
  const reducedMotion = usePrefersReducedMotion();
  const queryClient = useQueryClient();

  const [exampleIndex, setExampleIndex] = useState(0);
  const [briefFocused, setBriefFocused] = useState(false);
  const [drawing, setDrawing] = useState(false);
  const [siteBusy, setSiteBusy] = useState(false);
  const [siteError, setSiteError] = useState<string | null>(null);
  const [drawError, setDrawError] = useState<string | null>(null);
  const [acknowledged, setAcknowledged] = useState(false);
  const [reading, setReading] = useState(false);
  const [readError, setReadError] = useState<string | null>(null);
  const [limits, setLimits] = useState<Limits>({ fsi: '', height: '', setback: '' });
  // Shared with Explore cities ("Use in a brief"), so a place picked there is already chosen here.
  const chosen = useReferences(projectId);
  const references = chosen.map((p) => p.sample_id);
  const referenceChips = [
    ...fixtures.samples().map((s) => ({ sample_id: s.id, name: s.name })),
    ...chosen,
  ].filter((p, i, all) => all.findIndex((q) => q.sample_id === p.sample_id) === i);
  const [images, setImages] = useState<string[]>([]);

  // Rotate example briefs in the placeholder while the box is empty and idle.
  const briefEmpty = !ctx?.briefText;
  useEffect(() => {
    if (!briefEmpty || briefFocused || reducedMotion) return;
    const timer = setInterval(() => setExampleIndex((i) => (i + 1) % EXAMPLE_BRIEFS.length), 4000);
    return () => clearInterval(timer);
  }, [briefEmpty, briefFocused, reducedMotion]);

  if (!ctx) return null;

  const handleFile = async (file: File) => {
    setSiteError(null);
    if (!isAcceptedFile(file.name)) {
      const ext = file.name.includes('.') ? file.name.split('.').pop() : 'this';
      setSiteError(`We can't read .${ext} files. Upload a DXF, DWG, 3DM, KML or GeoJSON boundary.`);
      return;
    }
    setSiteBusy(true);
    try {
      const roads = await roadsFromFile(file);
      const site = await api.uploadSite(
        projectId,
        file,
        roads.length ? { adjacent_roads: roads } : undefined,
      );
      siteRulesStore.getState().reset(projectId, site.id);
      void queryClient.invalidateQueries({ queryKey: localDataKeys.status(projectId) });
      setAcknowledged(false);
      sendJourney(projectId, { type: 'SITE_SET', site });
    } catch (error) {
      setSiteError(
        errorText(
          error,
          "We couldn't read this file. Try exporting the boundary as DXF or GeoJSON.",
        ),
      );
    } finally {
      setSiteBusy(false);
    }
  };

  const handleDrawn = async (polygon: Parameters<typeof api.drawSite>[1]) => {
    setSiteBusy(true);
    setSiteError(null);
    setDrawError(null);
    try {
      const site = await api.drawSite(projectId, polygon);
      siteRulesStore.getState().reset(projectId, site.id);
      void queryClient.invalidateQueries({ queryKey: localDataKeys.status(projectId) });
      setAcknowledged(true);
      setDrawing(false);
      sendJourney(projectId, { type: 'SITE_SET', site });
    } catch (error) {
      setDrawError(errorText(error, "We couldn't use that boundary. Try drawing it again."));
    } finally {
      setSiteBusy(false);
    }
  };

  const ready = canReadBrief(ctx);

  const readBrief = async () => {
    if (!ctx.site || !ready) return;
    setReading(true);
    setReadError(null);
    try {
      const confirmed = ctx.site.confirmed_by_user ? ctx.site : await api.confirmSite(ctx.site.id);
      const userLimits = toUserLimits(limits);
      // Apply the building rules the designer accepted (suggested from the site's location).
      const suggestions = await queryClient
        .fetchQuery(suggestionsQuery(confirmed.id))
        .catch(() => undefined);
      const choice = getSiteRules(projectId, confirmed.id);
      const pack = effectivePack(choice, suggestions) ?? 'generic';
      // The brief is stored first: without a zone the site's comes from the land use mapped
      // around it, else from the brief's uses (W2a).
      const brief = await api.submitBrief(projectId, {
        text: ctx.briefText,
        ...(references.length ? { reference_sample_ids: references } : {}),
        ...(userLimits ? { user_limits: userLimits } : {}),
      });
      const { site } = await api.applyConstraints(
        confirmed.id,
        constraintsRequest(pack, effectiveInputs(choice, suggestions, pack), userLimits, brief.id),
      );
      // An unnamed project takes its name from the brief: refresh the name in the header.
      void queryClient.invalidateQueries({ queryKey: projectKeys.all });
      const { reading_fallback, ...intent } = await api.interpretIntent({
        brief_id: brief.id,
        site_id: site.id,
      });
      sendJourney(projectId, { type: 'SITE_SET', site });
      sendJourney(projectId, {
        type: 'INTENT_READY',
        intent,
        briefId: brief.id,
        readingFallback: reading_fallback ?? null,
      });
    } catch (error) {
      setReadError(
        errorText(error, "We couldn't read the brief just now. Your text is safe — try again."),
      );
      setReading(false);
    }
  };

  const disabledReason = !ctx.briefText.trim()
    ? 'Describe the place you want first.'
    : !ctx.site
      ? 'Add your site first.'
      : undefined;

  return (
    <StepSurface
      step="describe"
      title="Describe the place you want"
      lead="Write it the way you'd tell a colleague. Then add your site."
      primary={
        <PrimaryButton
          disabled={!ready}
          busy={reading}
          {...(disabledReason ? { disabledReason } : {})}
          onClick={readBrief}
        >
          {reading ? 'Reading your brief…' : 'Read my brief'}
        </PrimaryButton>
      }
    >
      <div className="describe">
        <TextArea
          label="Your brief"
          hideLabel
          size="lg"
          data-slash-focus=""
          value={ctx.briefText}
          placeholder={`For example: ${EXAMPLE_BRIEFS[exampleIndex]}`}
          onChange={(e) => sendJourney(projectId, { type: 'BRIEF_CHANGED', text: e.target.value })}
          onFocus={() => setBriefFocused(true)}
          onBlur={() => setBriefFocused(false)}
          rows={5}
        />

        {siteError ? <ErrorNotice title="That site file didn't work." message={siteError} /> : null}

        {ctx.site ? (
          <SitePreview
            site={ctx.site}
            acknowledged={acknowledged}
            onAcknowledge={() => setAcknowledged(true)}
            onReplace={() => sendJourney(projectId, { type: 'SITE_CLEARED' })}
            rules={<SiteRules projectId={projectId} site={ctx.site} />}
            status={<LocalDataStatus key={ctx.site.id} projectId={projectId} />}
          />
        ) : (
          <SiteDropZone
            busy={siteBusy}
            onFile={handleFile}
            onDraw={() => {
              setDrawError(null);
              setDrawing(true);
            }}
          />
        )}

        {drawing ? (
          <Suspense
            fallback={
              <p className="map-picker-loading" role="status">
                Opening the map…
              </p>
            }
          >
            <MapSitePicker
              projectId={projectId}
              busy={siteBusy}
              error={drawError}
              onUse={handleDrawn}
              onCancel={() => setDrawing(false)}
            />
          </Suspense>
        ) : null}

        {readError ? <ErrorNotice title="Your brief wasn't read." message={readError} /> : null}

        {chosen.length ? (
          // Quiet, read-only line: references picked in Explore cities travel with the brief.
          <p className="describe-references" data-testid="brief-references">
            {chosen.length === 1 ? 'Reference: ' : 'References: '}
            {chosen.map((p) => p.name).join(' · ')}
          </p>
        ) : null}

        <Disclosure
          id="describe.limits-references"
          label="Add limits or references"
          expandedLabel="Limits and references"
        >
          <div className="describe-more">
            <fieldset className="field-group">
              <legend>Limits</legend>
              <p className="field-group__hint">Anything stricter than the local code wins.</p>
              <div className="field-row">
                <label className="ds-input-field">
                  <span>Max built intensity (FSI)</span>
                  <input
                    className="ds-input"
                    inputMode="decimal"
                    value={limits.fsi}
                    onChange={(e) => setLimits({ ...limits, fsi: e.target.value })}
                  />
                </label>
                <label className="ds-input-field">
                  <span>Max height (m)</span>
                  <input
                    className="ds-input"
                    inputMode="decimal"
                    value={limits.height}
                    onChange={(e) => setLimits({ ...limits, height: e.target.value })}
                  />
                </label>
                <label className="ds-input-field">
                  <span>Front setback (m)</span>
                  <input
                    className="ds-input"
                    inputMode="decimal"
                    value={limits.setback}
                    onChange={(e) => setLimits({ ...limits, setback: e.target.value })}
                  />
                </label>
              </div>
            </fieldset>
            <fieldset className="field-group">
              <legend>References</legend>
              <p className="field-group__hint">Cities whose character you want to borrow.</p>
              <div className="chip-row">
                {referenceChips.map((s) => (
                  <Chip
                    key={s.sample_id}
                    pressed={references.includes(s.sample_id)}
                    onPressedChange={(on) =>
                      on
                        ? referencesStore.getState().add(projectId, s)
                        : referencesStore.getState().remove(projectId, s.sample_id)
                    }
                  >
                    {s.name}
                  </Chip>
                ))}
              </div>
              <label className="ds-button ds-button--quiet ds-button--sm file-button">
                Attach reference images
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  className="visually-hidden"
                  onChange={(e) =>
                    setImages(Array.from(e.currentTarget.files ?? []).map((f) => f.name))
                  }
                />
              </label>
              {images.length ? (
                <p className="field-group__hint">
                  {images.length} image{images.length === 1 ? '' : 's'} attached
                </p>
              ) : null}
            </fieldset>
          </div>
        </Disclosure>
      </div>
    </StepSurface>
  );
}
