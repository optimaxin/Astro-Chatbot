import { describe, expect, it } from 'vitest';
import type { HealthConsent, HealthDeletion } from '../types';
import { deletionNotice, healthGate, splitConsentText } from './healthConsent';

const consent = (over: Partial<HealthConsent> = {}): HealthConsent => ({
  version: '2026-12-health-v1', text: 'One.\n\nTwo.\n\n\nThree.', retention_days: 7, accepted: false, accepted_version: null,
  accepted_at: null, judge_opt_in: false, ...over,
});

describe('healthGate', () => {
  it('never gates the other personas', () => {
    for (const p of ['astrology', 'love', 'career'] as const) {
      expect(healthGate(p, null, false)).toBe('open');
      expect(healthGate(p, consent(), true)).toBe('open');
    }
  });

  it('locks Health until the consent state is known, then shows the blocking modal', () => {
    expect(healthGate('health', null, false)).toBe('checking');
    expect(healthGate('health', consent(), false)).toBe('consent');
  });

  it('opens Health only for an accepted CURRENT version (the server reports accepted=false for an older one)', () => {
    expect(healthGate('health', consent({ accepted: true, accepted_version: '2026-12-health-v1' }), false)).toBe('open');
    expect(healthGate('health', consent({ accepted: false, accepted_version: '2026-01-health-v0' }), false)).toBe('consent');
  });

  it('keeps the tab unusable after Decline, and when the consent cannot be loaded', () => {
    expect(healthGate('health', consent(), true)).toBe('declined');
    expect(healthGate('health', null, false, true)).toBe('declined');
  });

  it('a decline never overrides an accepted consent', () => {
    expect(healthGate('health', consent({ accepted: true }), true)).toBe('open');
  });
});

describe('splitConsentText', () => {
  it('splits on blank lines and drops empties', () => {
    expect(splitConsentText(consent().text)).toEqual(['One.', 'Two.', 'Three.']);
    expect(splitConsentText('')).toEqual([]);
  });
});

describe('deletionNotice', () => {
  const result = (aicore: HealthDeletion['aicore']): HealthDeletion => ({
    conversation_id: 'che-1', complete: aicore.status !== 'failed', experiments: { redacted: 2 },
    persona_sessions: { deleted: 1, kept_for_retry: aicore.status === 'failed' }, aicore,
  });

  it('confirms a full deletion', () => {
    expect(deletionNotice(result({ status: 'deleted' }))).toEqual({ complete: true, message: expect.stringContaining('Playground and the AI service') });
  });

  it('explains an already-expired AI service copy and a conversation that never had one', () => {
    expect(deletionNotice(result({ status: 'not_found' })).message).toContain('already expired');
    expect(deletionNotice(result({ status: 'no_session' })).message).toBe('This Health conversation was deleted from the Playground.');
  });

  it('reports an AI service failure as incomplete and says how to retry', () => {
    const n = deletionNotice(result({ status: 'failed', detail: 'Session deletion is temporarily unavailable on the AI service.' }));
    expect(n.complete).toBe(false);
    expect(n.message).toContain('erased from the Playground');
    expect(n.message).toContain('temporarily unavailable');
    expect(n.message).toContain('again to retry');
  });
});
