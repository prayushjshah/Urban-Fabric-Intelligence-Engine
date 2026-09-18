import type { ReadingFallback } from '@/api';
import { Button } from '@/design-system/components';
import { canReadAgain, READING_TEXT } from './reading';

/**
 * Review, only when the brief was read without the language model: one quiet line saying so, in
 * plain words (never an error code), and "Read again" when trying again can help. Everything on
 * Review still works with the basic reading.
 */
export function ReadingNotice({
  fallback,
  busy,
  onReadAgain,
}: {
  fallback: ReadingFallback;
  busy: boolean;
  onReadAgain: () => void;
}) {
  return (
    <div className="reading-notice" role="note">
      <p className="reading-notice__text">{READING_TEXT[fallback]}</p>
      {canReadAgain(fallback) ? (
        <Button variant="quiet" size="sm" disabled={busy} onClick={onReadAgain}>
          {busy ? 'Reading…' : 'Read again'}
        </Button>
      ) : null}
    </div>
  );
}
