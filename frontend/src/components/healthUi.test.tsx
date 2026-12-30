// Server-rendered markup checks (the frontend test setup has no DOM): the consent modal cannot be dismissed into the
// chat, the locked tab offers no composer, and only the Health tab carries the delete control.
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { HealthConsent } from '../types';
import ChatPanel from './ChatPanel';
import HealthConsentModal from './HealthConsentModal';
import HealthLocked from './HealthLocked';

const consent = (over: Partial<HealthConsent> = {}): HealthConsent => ({
  version: '2026-12-health-v1', text: 'Health is not a doctor.\n\nIn an emergency call 112.', retention_days: 7, accepted: false,
  accepted_version: null, accepted_at: null, judge_opt_in: false, ...over,
});
const noop = () => undefined;

describe('HealthConsentModal', () => {
  const html = renderToStaticMarkup(<HealthConsentModal consent={consent()} busy={false} error="" onAccept={noop} onDecline={noop} />);

  it('is a blocking dialog that shows the server text and version', () => {
    expect(html).toContain('role="dialog"');
    expect(html).toContain('aria-modal="true"');
    expect(html).toContain('Health is not a doctor.');
    expect(html).toContain('call 112');
    expect(html).toContain('2026-12-health-v1');
  });

  it('offers only Decline and Accept: no close button, and the AI judge box starts unticked', () => {
    expect(html).toContain('>Decline<');
    expect(html).toContain('I understand and accept');
    expect(html).not.toMatch(/aria-label="Close"|&times;|×/);
    expect(html).toMatch(/<input type="checkbox"(?![^>]*checked)/);
  });

  it('shows a saved opt-in when reviewing an accepted consent, with Close instead of Decline', () => {
    const reviewing = renderToStaticMarkup(
      <HealthConsentModal consent={consent({ accepted: true, judge_opt_in: true })} busy={false} error="" onAccept={noop} onDecline={noop} />);
    expect(reviewing).toContain('>Close<');
    expect(reviewing).toContain('Save my choice');
    expect(reviewing).toMatch(/<input type="checkbox"[^>]*checked/);
  });

  it('disables both buttons while saving and shows an error', () => {
    const busy = renderToStaticMarkup(<HealthConsentModal consent={consent()} busy error="Could not save" onAccept={noop} onDecline={noop} />);
    expect(busy.match(/disabled=""/g)?.length).toBeGreaterThanOrEqual(3);
    expect(busy).toContain('Could not save');
  });
});

describe('HealthLocked', () => {
  it('has no composer while consent is pending or declined', () => {
    for (const gate of ['checking', 'consent', 'declined'] as const) {
      const html = renderToStaticMarkup(<HealthLocked gate={gate} onReview={noop} />);
      expect(html).not.toContain('<textarea');
    }
    expect(renderToStaticMarkup(<HealthLocked gate="declined" onReview={noop} />)).toContain('Read the consent');
  });
});

describe('ChatPanel delete control', () => {
  const base = {
    turns: [], loading: false, pacing: false, selectedId: null, selected: null, mode: 'persona_chat' as const,
    onSelect: noop, onSend: noop, onNewConversation: noop, language: 'auto' as const, onLanguageChange: noop,
  };

  it('shows "Delete this Health conversation" only for Health', () => {
    const health = renderToStaticMarkup(<ChatPanel {...base} persona="health" personaLabel="Health" onDeleteConversation={async () => undefined} />);
    expect(health).toContain('Delete this Health conversation');
    const love = renderToStaticMarkup(<ChatPanel {...base} persona="love" personaLabel="Love" onDeleteConversation={async () => undefined} />);
    expect(love).not.toContain('Delete this Health conversation');
  });

  it('shows the result of the last delete', () => {
    const html = renderToStaticMarkup(<ChatPanel {...base} persona="health" personaLabel="Health" onDeleteConversation={async () => undefined}
      deleteNotice={{ complete: false, message: 'Press delete again to retry.' }} />);
    expect(html).toContain('Press delete again to retry.');
  });
});
