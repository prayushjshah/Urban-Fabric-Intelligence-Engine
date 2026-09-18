import type { ReadingFallback } from '@/api';

/** Plain words for a brief read without the language model (never an error code). */
export const READING_TEXT: Record<ReadingFallback, string> = {
  unavailable:
    'Read with basic understanding — the language model is busy right now. Read it again for a fuller reading.',
  quota:
    "Read with basic understanding — the language model has reached today's limit. It will be back tomorrow for a fuller reading.",
  not_configured:
    "Read with basic understanding — the language model isn't set up here, so only the key words were read.",
};

/** Whether "Read again" can help (a busy model; not today's limit or a missing model). */
export const canReadAgain = (fallback: ReadingFallback | null | undefined) =>
  fallback === 'unavailable';
