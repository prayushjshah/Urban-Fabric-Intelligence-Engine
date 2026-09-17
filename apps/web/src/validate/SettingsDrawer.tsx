import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useId, useState } from 'react';
import { api, ApiError, type DataSettings } from '@/api';
import { Button, Drawer } from '@/design-system/components';
import { validateKeys } from './queries';

/**
 * Data settings for data admins, one click from the avatar menu (contracts/ui-validation.md §B):
 * required reviews per area (2–5, default 2). Changes apply to areas not yet verified and are
 * recorded in each area's history.
 */
export function SettingsDrawer({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const settings = useQuery({
    queryKey: validateKeys.settings,
    queryFn: () => api.getDataSettings(),
    enabled: open,
  });
  return (
    <Drawer
      open={open}
      onOpenChange={onOpenChange}
      title="Data settings"
      description="How local city data is checked before it joins the main library."
    >
      {settings.isPending ? (
        <p className="muted" role="status">
          Loading settings…
        </p>
      ) : settings.isError ? (
        <p role="alert">Settings couldn't be loaded. Close this and try again.</p>
      ) : (
        <SettingsForm initial={settings.data} />
      )}
    </Drawer>
  );
}

function SettingsForm({ initial }: { initial: DataSettings }) {
  const queryClient = useQueryClient();
  const fieldId = useId();
  const [required, setRequired] = useState(initial.required_reviews);
  const [message, setMessage] = useState('');

  const save = useMutation({
    mutationFn: () => api.updateDataSettings({ required_reviews: required }),
    onSuccess: async (next) => {
      setMessage(`Saved. Areas not yet verified now need ${next.required_reviews} reviews.`);
      queryClient.setQueryData(validateKeys.settings, next);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: validateKeys.queue }),
        queryClient.invalidateQueries({ queryKey: ['validate', 'area'] }),
      ]);
    },
    onError: (e) =>
      setMessage(e instanceof ApiError ? e.problem.message : "Settings weren't saved. Try again."),
  });

  return (
    <form
      className="settings-form"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <div className="ds-input-field">
        <label htmlFor={fieldId}>Required reviews per area</label>
        <select
          id={fieldId}
          className="ds-input"
          value={required}
          onChange={(e) => setRequired(Number(e.target.value))}
          aria-describedby={`${fieldId}-hint`}
        >
          {[2, 3, 4, 5].map((n) => (
            <option key={n} value={n}>
              {n} reviews
            </option>
          ))}
        </select>
        <span id={`${fieldId}-hint`} className="site-rules__hint">
          Each review must come from a different validator. At most 5 validators can review an area.
          Applies to areas not yet verified.
        </span>
      </div>
      <Button type="submit" disabled={save.isPending}>
        Save settings
      </Button>
      <p role="status" className="settings-form__status">
        {message}
      </p>
    </form>
  );
}
