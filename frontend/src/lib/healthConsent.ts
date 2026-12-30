// Pure rules for the Health consent gate and the delete-conversation result. No React, no network: easy to test.
import type { ChatPersona, HealthConsent, HealthDeletion } from '../types';

/**
 * What the Health tab shows:
 *  - 'open'     : not Health, or current consent accepted: the chat works
 *  - 'checking' : Health selected, consent state not loaded yet (the chat stays locked)
 *  - 'consent'  : the blocking modal is shown and the chat is locked
 *  - 'declined' : the tester said no; the tab stays unusable until they review the consent again
 * The server enforces consent on every turn regardless; this only decides what the browser shows.
 */
export type HealthGate = 'open' | 'checking' | 'consent' | 'declined';

export function healthGate(
  persona: ChatPersona, consent: HealthConsent | null, declined: boolean, loadFailed = false,
): HealthGate {
  if (persona !== 'health') return 'open';
  if (!consent) return loadFailed ? 'declined' : 'checking';
  if (consent.accepted) return 'open';
  return declined ? 'declined' : 'consent';
}

/** The consent text is plain paragraphs separated by a blank line. */
export const splitConsentText = (text: string): string[] => text.split(/\n{2,}/).map(p => p.trim()).filter(Boolean);

/** A short message for the tester after a delete: what was removed, and anything that still needs a retry. */
export function deletionNotice(r: HealthDeletion): { complete: boolean; message: string } {
  if (r.aicore.status === 'failed') {
    return {
      complete: false,
      message: `Your messages were erased from the Playground, but the AI service could not confirm deleting its copy`
        + `${r.aicore.detail ? ` (${r.aicore.detail})` : ''}. Press "Delete this Health conversation" again to retry.`,
    };
  }
  const where = r.aicore.status === 'deleted' ? 'the Playground and the AI service'
    : r.aicore.status === 'not_found' ? 'the Playground (the AI service had already expired its copy)'
      : 'the Playground';
  return { complete: true, message: `This Health conversation was deleted from ${where}.` };
}
