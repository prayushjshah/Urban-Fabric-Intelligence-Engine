import { useNavigate } from 'react-router';
import { EmptyState, PrimaryButton } from '@/design-system/components';

export function NotFound() {
  const navigate = useNavigate();
  return (
    <main className="surface surface--centered" data-surface="">
      <h1 className="visually-hidden">Page not found</h1>
      <EmptyState
        message="This page doesn't exist — your projects are one click away."
        action={<PrimaryButton onClick={() => navigate('/')}>Go to projects</PrimaryButton>}
      />
    </main>
  );
}
