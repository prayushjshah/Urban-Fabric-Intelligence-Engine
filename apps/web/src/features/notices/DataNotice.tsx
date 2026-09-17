import * as Dialog from '@radix-ui/react-dialog';
import { useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api, ApiError, type DataNotice as Notice, type LocalDataRefresh } from '@/api';
import { Button, Disclosure, ErrorNotice, PrimaryButton } from '@/design-system/components';
import { localDataKeys, useDataStatus } from '@/features/localData/queries';
import { useJourney } from '@/journey/store';
import './notices.css';

const TITLES: Record<Notice['kind'], string> = {
  now_provisional: 'Your site now uses provisional local data',
  verified: 'Local data for your site was verified',
  verified_with_changes: 'Local data for your site was verified',
  returned_to_review: 'Local data for your site went back to review',
  rolled_back: 'Local data for your site returned to an earlier version',
  layer_missing: 'Some local data is missing for your site',
};

/** Kinds where re-checking the site on verified data makes sense. */
const REFRESHABLE = new Set<Notice['kind']>(['verified', 'verified_with_changes', 'rolled_back']);

/**
 * One-time notice when a project's local data changes (contracts/ui-validation.md §A, "Notices").
 * One primary action ("Refresh with verified data"), a quiet "Later", and "What changed" one click
 * away listing only the changes that affect the site. Existing designs never change silently.
 */
export function DataNotice({
  notice,
  siteId,
  onRefresh,
  onClose,
}: {
  notice: Notice;
  siteId: string | null;
  onRefresh: (siteId: string) => Promise<LocalDataRefresh>;
  onClose: (seen: boolean) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<LocalDataRefresh | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refreshable = REFRESHABLE.has(notice.kind) && !!siteId;

  const refresh = async () => {
    if (!siteId) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await onRefresh(siteId));
    } catch (e) {
      setError(
        e instanceof ApiError
          ? e.problem.message
          : "We couldn't re-check your site just now. Your design is unchanged; try again.",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog.Root open onOpenChange={(open) => !open && onClose(result !== null)}>
      <Dialog.Portal>
        <Dialog.Overlay className="notice-dialog__overlay" />
        <Dialog.Content className="notice-dialog" data-notice={notice.kind}>
          <Dialog.Title className="notice-dialog__title">{TITLES[notice.kind]}</Dialog.Title>
          <Dialog.Description className="notice-dialog__summary">
            {notice.summary} Your existing designs keep the data they were made with.
          </Dialog.Description>

          {notice.changes.length ? (
            <Disclosure id="notice.what-changed" label="What changed">
              <ul className="notice-dialog__changes">
                {notice.changes.map((change) => (
                  <li key={`${change.what}-${change.new}`}>
                    <span className="notice-dialog__what">{change.what}</span>
                    <span>
                      {change.old} → {change.new}
                    </span>
                    {change.affects ? <span className="muted">{change.affects}</span> : null}
                  </li>
                ))}
              </ul>
            </Disclosure>
          ) : null}

          {error ? <ErrorNotice title="Not refreshed." message={error} /> : null}
          {result ? (
            <div className="notice-dialog__result" role="status">
              <p>{result.summary}</p>
              {result.conflicts.length ? (
                <ul>
                  {result.conflicts.map((c) => (
                    <li key={c.message}>{c.message}</li>
                  ))}
                </ul>
              ) : null}
            </div>
          ) : null}

          <div className="notice-dialog__actions">
            {result ? (
              <PrimaryButton onClick={() => onClose(true)}>Done</PrimaryButton>
            ) : refreshable ? (
              <>
                <Button variant="quiet" onClick={() => onClose(true)}>
                  Later
                </Button>
                <PrimaryButton busy={busy} onClick={refresh}>
                  Refresh with verified data
                </PrimaryButton>
              </>
            ) : (
              <PrimaryButton onClick={() => onClose(true)}>Got it</PrimaryButton>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** Shows the project's first unseen notice, once. Mounted on journey surfaces. */
export function DataNoticeHost({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const status = useDataStatus(projectId);
  const siteId = useJourney(projectId)?.context.site?.id ?? null;
  const [closed, setClosed] = useState<string[]>([]);
  const notice = status.data?.notices.find((n) => !n.seen_at && !closed.includes(n.id));
  if (!notice) return null;

  const close = (seen: boolean) => {
    setClosed((c) => [...c, notice.id]);
    if (seen) {
      void api
        .markDataNoticeSeen(projectId, notice.id)
        .catch(() => undefined)
        .finally(() =>
          queryClient.invalidateQueries({ queryKey: localDataKeys.status(projectId) }),
        );
    }
  };

  return (
    <DataNotice
      key={notice.id}
      notice={notice}
      siteId={notice.site_id ?? siteId}
      onRefresh={(id) => api.refreshLocalData(id)}
      onClose={close}
    />
  );
}
