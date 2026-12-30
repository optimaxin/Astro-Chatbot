import type { HealthGate } from '../lib/healthConsent';

interface Props {
  gate: Exclude<HealthGate, 'open'>;
  onReview: () => void;
}

/** Shown instead of the chat while Health has no current consent. Nothing can be typed or sent from here. */
export default function HealthLocked({ gate, onReview }: Props) {
  return (
    <main className="panel chat health-locked" aria-label="Health locked">
      {gate === 'checking' ? (
        <p className="empty center">Checking your Health consent…</p>
      ) : (
        <div className="empty-chat">
          <p className="empty-title">Health is locked</p>
          <p className="empty">
            Health can only be used after you read and accept its consent. You can still use the other personas.
          </p>
          <button className="btn primary" onClick={onReview}>Read the consent</button>
        </div>
      )}
    </main>
  );
}
