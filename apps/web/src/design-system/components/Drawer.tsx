import * as Dialog from '@radix-ui/react-dialog';
import type { ReactNode } from 'react';

export interface DrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  children: ReactNode;
}

/** Side drawer for one-click detail ("Why?", all parameters). Focus-trapped; Esc closes. */
export function Drawer({ open, onOpenChange, title, description, children }: DrawerProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="ds-drawer__overlay" />
        <Dialog.Content className="ds-drawer">
          <header className="ds-drawer__header">
            <Dialog.Title className="ds-drawer__title">{title}</Dialog.Title>
            <Dialog.Close className="ds-icon-button" aria-label="Close">
              <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
                <path
                  d="M3.5 3.5l9 9m0-9l-9 9"
                  stroke="currentColor"
                  strokeWidth="1.6"
                  strokeLinecap="round"
                />
              </svg>
            </Dialog.Close>
          </header>
          <Dialog.Description className="ds-drawer__description">{description}</Dialog.Description>
          <div className="ds-drawer__body">{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
