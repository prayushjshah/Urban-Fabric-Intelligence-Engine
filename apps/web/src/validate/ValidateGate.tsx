import type { ReactNode } from 'react';
import { NotFound } from '@/app/NotFound';
import { hasCapability, useCapabilities } from '@/features/localData/queries';
import './validate.css';

/**
 * Role gate for the validation window (FR-030). People without the validator capability get the
 * same calm not-found page as any unknown address, and nothing about the queue is fetched.
 */
export function ValidateGate({ children }: { children: ReactNode }) {
  const capabilities = useCapabilities();
  if (capabilities.isPending) {
    return (
      <main className="surface surface--centered" data-surface="" aria-busy="true">
        <h1 className="visually-hidden">Loading</h1>
        <p className="muted validate-loading" role="status">
          Loading…
        </p>
      </main>
    );
  }
  if (!hasCapability(capabilities.data, 'validator')) return <NotFound />;
  return <>{children}</>;
}
