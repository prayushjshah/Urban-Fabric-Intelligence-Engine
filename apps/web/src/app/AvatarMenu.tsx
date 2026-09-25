import * as Menu from '@radix-ui/react-dropdown-menu';
import { useId, useState } from 'react';
import { useNavigate, useParams } from 'react-router';
import { CompanyMark } from '@/design-system/components';
import { hasCapability, useCapabilities } from '@/features/localData/queries';
import { SettingsDrawer } from '@/validate/SettingsDrawer';
import { usePreferences, type ThemePreference, type Units } from '@/state/preferences';
import { useProjectConfidentiality } from './queries';
import { currentUser } from './session';

/**
 * Avatar menu: everything global lives here, one click away (ui-disclosure.md, chrome). Inside a
 * project it also holds the project's one quiet setting, "Restricted client brief" (RFC-0003).
 */
export function AvatarMenu() {
  const navigate = useNavigate();
  const { projectId } = useParams();
  const confidentiality = useProjectConfidentiality(projectId);
  const restrictedHintId = useId();
  const theme = usePreferences((s) => s.theme);
  const units = usePreferences((s) => s.units);
  const setTheme = usePreferences((s) => s.setTheme);
  const setUnits = usePreferences((s) => s.setUnits);
  const capabilities = useCapabilities();
  const [settingsOpen, setSettingsOpen] = useState(false);
  const validator = hasCapability(capabilities.data, 'validator');
  const dataAdmin = hasCapability(capabilities.data, 'data_admin');

  return (
    <>
      <Menu.Root modal={false}>
        <Menu.Trigger className="avatar" aria-label={`Account menu for ${currentUser.name}`}>
          <span aria-hidden="true">{currentUser.initials}</span>
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Content className="menu" align="end" sideOffset={8}>
            <div className="menu__identity">
              <p className="menu__name">{currentUser.name}</p>
              <p className="menu__meta">{currentUser.organisation}</p>
            </div>
            <Menu.Separator className="menu__separator" />
            <Menu.Item className="menu__item" onSelect={() => navigate('/')}>
              Projects
            </Menu.Item>
            <Menu.Item
              className="menu__item"
              onSelect={() =>
                navigate(
                  projectId ? `/explore?project=${encodeURIComponent(projectId)}` : '/explore',
                )
              }
            >
              Explore cities
            </Menu.Item>
            <Menu.Item className="menu__item" disabled>
              Organisation
            </Menu.Item>
            {validator ? (
              <Menu.Item className="menu__item" onSelect={() => navigate('/validate')}>
                Validation
              </Menu.Item>
            ) : null}
            {dataAdmin ? (
              <Menu.Item className="menu__item" onSelect={() => setSettingsOpen(true)}>
                Data settings
              </Menu.Item>
            ) : null}
            {confidentiality.project ? (
              <>
                <Menu.Separator className="menu__separator" />
                <Menu.Label className="menu__label">This project</Menu.Label>
                <Menu.CheckboxItem
                  className="menu__item menu__item--radio"
                  checked={confidentiality.restricted}
                  disabled={confidentiality.pending}
                  onCheckedChange={(checked) => confidentiality.setRestricted(checked === true)}
                  aria-describedby={restrictedHintId}
                >
                  <Menu.ItemIndicator className="menu__check">●</Menu.ItemIndicator>
                  Restricted client brief
                </Menu.CheckboxItem>
                <p className="menu__meta menu__hint" id={restrictedHintId}>
                  {confidentiality.failed
                    ? "This setting wasn't saved. Try again."
                    : 'Keeps no notes from the brief and never uses it for training.'}
                </p>
              </>
            ) : null}
            <Menu.Separator className="menu__separator" />
            <Menu.Label className="menu__label">Units</Menu.Label>
            <Menu.RadioGroup value={units} onValueChange={(v) => setUnits(v as Units)}>
              <Menu.RadioItem className="menu__item menu__item--radio" value="metric">
                <Menu.ItemIndicator className="menu__check">●</Menu.ItemIndicator>
                Metric
              </Menu.RadioItem>
              <Menu.RadioItem className="menu__item menu__item--radio" value="imperial">
                <Menu.ItemIndicator className="menu__check">●</Menu.ItemIndicator>
                Imperial
              </Menu.RadioItem>
            </Menu.RadioGroup>
            <Menu.Separator className="menu__separator" />
            <Menu.Label className="menu__label">Theme</Menu.Label>
            <Menu.RadioGroup value={theme} onValueChange={(v) => setTheme(v as ThemePreference)}>
              {(['system', 'light', 'dark'] as const).map((value) => (
                <Menu.RadioItem key={value} className="menu__item menu__item--radio" value={value}>
                  <Menu.ItemIndicator className="menu__check">●</Menu.ItemIndicator>
                  {value === 'system' ? 'Match my device' : value === 'light' ? 'Light' : 'Dark'}
                </Menu.RadioItem>
              ))}
            </Menu.RadioGroup>
            <Menu.Separator className="menu__separator" />
            <Menu.Item className="menu__item" onSelect={() => navigate('/evidence')}>
              Evidence
            </Menu.Item>
            <Menu.Item className="menu__item" disabled>
              Help
            </Menu.Item>
            <Menu.Item className="menu__item" onSelect={() => navigate('/')}>
              Sign out
            </Menu.Item>
            <Menu.Separator className="menu__separator" />
            {/* About line: product, company and model. Text only — not a menu item. */}
            <div className="menu__about">
              <p className="colophon">
                Pingala <span className="colophon__by">by</span>{' '}
                {/* A menu may only own menu items, so the mark's img role stays out of the
                    accessibility tree here and its name is plain text. */}
                <span aria-hidden="true">
                  <CompanyMark height={13} />
                </span>
                <span className="visually-hidden">UrbanLM</span>
              </p>
              <p className="menu__meta">Model: Pingala 1</p>
            </div>
          </Menu.Content>
        </Menu.Portal>
      </Menu.Root>
      {dataAdmin ? <SettingsDrawer open={settingsOpen} onOpenChange={setSettingsOpen} /> : null}
    </>
  );
}
