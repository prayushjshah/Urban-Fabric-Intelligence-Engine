/**
 * The mock server's database (mock mode only). The in-browser mock stands in for the gateway, so
 * its projects must outlive a reload the way the server's do: they are kept in IndexedDB — not in
 * local or session storage, which belong to the client and may be cleared. Without IndexedDB
 * (unit tests, blocked site data) the mock simply forgets on reload.
 */

const DB_NAME = 'pingala-mock-server';
const STORE = 'records';
const KEY = 'v1';

/** Pending writes, for end-to-end tests that reload right after a change. */
function pending(delta: number): void {
  const g = globalThis as { __pingalaMockSaving?: number };
  g.__pingalaMockSaving = Math.max(0, (g.__pingalaMockSaving ?? 0) + delta);
}

function openDb(): Promise<IDBDatabase | null> {
  return new Promise((resolve) => {
    let request: IDBOpenDBRequest;
    try {
      if (typeof indexedDB === 'undefined') {
        resolve(null);
        return;
      }
      request = indexedDB.open(DB_NAME, 1);
    } catch {
      resolve(null);
      return;
    }
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => resolve(null);
    request.onblocked = () => resolve(null);
  });
}

let dbPromise: Promise<IDBDatabase | null> | null = null;
const db = () => (dbPromise ??= openDb());

/** The records saved by an earlier page of this browser profile, or null. */
export async function loadMockRecords<T>(): Promise<T | null> {
  const handle = await db();
  if (!handle) return null;
  return new Promise((resolve) => {
    try {
      const request = handle.transaction(STORE, 'readonly').objectStore(STORE).get(KEY);
      request.onsuccess = () => resolve((request.result as T | undefined) ?? null);
      request.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

/** Replace the saved records (structured-cloned by IndexedDB). */
export async function saveMockRecords(records: unknown): Promise<void> {
  pending(1);
  try {
    const handle = await db();
    if (!handle) return;
    await new Promise<void>((resolve) => {
      try {
        const tx = handle.transaction(STORE, 'readwrite');
        tx.objectStore(STORE).put(records, KEY);
        tx.oncomplete = () => resolve();
        tx.onerror = () => resolve();
        tx.onabort = () => resolve();
      } catch {
        resolve();
      }
    });
  } finally {
    pending(-1);
  }
}
