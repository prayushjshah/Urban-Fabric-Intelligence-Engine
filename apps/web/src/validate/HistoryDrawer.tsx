import { Drawer } from '@/design-system/components';
import { useAreaHistory } from './queries';

const when = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  hour: '2-digit',
  minute: '2-digit',
});

/** Audit history of an area (one click): who did what, when, with before and after values. */
export function HistoryDrawer({
  areaVersionId,
  areaName,
  open,
  onOpenChange,
}: {
  areaVersionId: string;
  areaName: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const history = useAreaHistory(open ? areaVersionId : null);
  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title="Area history"
      description={`Every collection, decision and review for ${areaName}, newest first.`}
    >
      {history.isPending ? (
        <p className="muted" role="status">
          Loading the history…
        </p>
      ) : history.isError ? (
        <p role="alert">The history couldn't be loaded. Close this and try again.</p>
      ) : history.data.length === 0 ? (
        <p className="muted">Nothing has happened here yet.</p>
      ) : (
        <ol className="history-list">
          {history.data.map((entry) => (
            <li key={entry.id} className="history-list__entry">
              <p className="history-list__action">
                <span className="history-list__actor">{entry.actor}</span> · {entry.action}
              </p>
              <p className="history-list__meta">
                {entry.entity} · <time dateTime={entry.at}>{when.format(new Date(entry.at))}</time>
              </p>
              {entry.before || entry.after ? (
                <p className="history-list__change">
                  {entry.before ?? '—'} → {entry.after ?? '—'}
                </p>
              ) : null}
              {entry.reason ? <p className="history-list__reason">“{entry.reason}”</p> : null}
            </li>
          ))}
        </ol>
      )}
    </Drawer>
  );
}
