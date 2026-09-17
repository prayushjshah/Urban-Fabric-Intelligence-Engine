import { lazy, Suspense } from 'react';
import type { ModelViewProps } from './ModelView';

const ModelView = lazy(() => import('./ModelView').then((m) => ({ default: m.ModelView })));

/** Code-split 3D viewer: three.js loads only on the steps that show the model. */
export function LazyModelView(props: ModelViewProps) {
  return (
    <Suspense fallback={<div className="model-view" aria-busy="true" />}>
      <ModelView {...props} />
    </Suspense>
  );
}
