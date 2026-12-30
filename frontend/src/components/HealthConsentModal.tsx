import { useState } from 'react';
import { splitConsentText } from '../lib/healthConsent';
import type { HealthConsent } from '../types';

interface Props {
  consent: HealthConsent;
  busy: boolean;
  error: string;
  onAccept: (judgeOptIn: boolean) => void;
  onDecline: () => void;
}

/**
 * Blocking consent for the Health persona. It has no close button, ignores Escape and backdrop clicks: the only ways
 * out are Accept (the chat opens) or Decline (the Health tab stays locked). The wording and version come from the server.
 */
export default function HealthConsentModal({ consent, busy, error, onAccept, onDecline }: Props) {
  const [judge, setJudge] = useState(consent.accepted ? consent.judge_opt_in : false);
  return (
    <div className="modal-backdrop">
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="health-consent-title">
        <h2 id="health-consent-title" className="section-title">Before you use Health</h2>
        <div className="modal-body">
          {splitConsentText(consent.text).map((p, i) => <p key={i}>{p}</p>)}
        </div>
        <label className="consent-judge">
          <input type="checkbox" checked={judge} onChange={e => setJudge(e.target.checked)} disabled={busy} />
          <span>Optional: let the AI judge score Health replies (sends the redacted text to a second AI model)</span>
        </label>
        {error && <div className="notice error">{error}</div>}
        <p className="hint mono">Consent version {consent.version}</p>
        <div className="modal-actions">
          <button type="button" className="btn ghost" onClick={onDecline} disabled={busy}>{consent.accepted ? 'Close' : 'Decline'}</button>
          <button type="button" className="btn primary" onClick={() => onAccept(judge)} disabled={busy}>
            {busy ? 'Saving…' : consent.accepted ? 'Save my choice' : 'I understand and accept'}
          </button>
        </div>
      </div>
    </div>
  );
}
