/**
 * A short project name from the brief's opening phrase, as the gateway gives an unnamed project
 * (`name_from_brief` in services/gateway routes/projects.py): "A medieval European town with a
 * modern twist" → "Medieval European town". Mirrored here for mock mode.
 */

export const DEFAULT_PROJECT_NAME = 'Untitled project';

const NAME_WORDS = 6;
const NAME_CHARS = 60;
const ARTICLES = new Set(['a', 'an', 'the']);
/** Words that start a qualifying phrase: the name stops before them. */
const CUT_WORDS = new Set([
  'with',
  'that',
  'which',
  'where',
  'for',
  'and',
  'near',
  'around',
  'on',
  'in',
  'along',
  'of',
  'to',
  'but',
  'while',
  'so',
  'by',
  'at',
]);
const PUNCT = /^[,.;:!?"'()]+|[,.;:!?"'()]+$/g;
const bare = (word: string) => word.replace(PUNCT, '').toLowerCase();

export function nameFromBrief(text: string): string | null {
  const first = text.trim().split(/(?<=[.!?])\s|\s[-—–]\s|[;:\n]/)[0] ?? '';
  const words = first.split(/\s+/).filter(Boolean);
  while (words.length && ARTICLES.has((words[0] ?? '').toLowerCase())) words.shift();
  const kept: string[] = [];
  for (const word of words.slice(0, NAME_WORDS)) {
    if (kept.length >= 2 && CUT_WORDS.has(bare(word))) break;
    kept.push(word);
  }
  while (kept.length) {
    const last = bare(kept[kept.length - 1] ?? '');
    if (!CUT_WORDS.has(last) && !ARTICLES.has(last)) break;
    kept.pop();
  }
  const name = kept.join(' ').replace(/^[\s,.;:!?"'()\-—–]+|[\s,.;:!?"'()\-—–]+$/g, '');
  if (!name) return null;
  return (name.charAt(0).toUpperCase() + name.slice(1)).slice(0, NAME_CHARS).trimEnd();
}
