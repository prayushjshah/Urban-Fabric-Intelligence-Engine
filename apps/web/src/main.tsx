import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from '@/app/App';
import { applyTheme, preferencesStore } from '@/state/preferences';
import '@/design-system/global.css';
import '@/app/app.css';

applyTheme(preferencesStore.getState().theme);

const root = document.getElementById('root');
if (!root) throw new Error('Root element missing');

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
