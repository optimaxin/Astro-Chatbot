import type { Experiment } from '../types';
import { fmtCost, fmtInt, fmtScore } from '../format';

interface Props {
  experiment: Experiment | null;
  evaluating: boolean;
  error: string;
  onEvaluate: () => void;
}

const LABELS: Record<string, string> = {
  relevance: 'Relevance',
  accuracy: 'Accuracy',
  human_likeness: 'Human-like',
  tone: 'Tone',
  conciseness: 'Conciseness',
  context_awareness: 'Context awareness',
  emoji_usage: 'Emoji usage',
  language_preservation: 'Language kept',
  chart_consistency: 'Chart consistency',
};

const FINDING_LABELS: Record<string, string> = {
  language_mismatch: 'Language mismatch',
  duplicate_reply: 'Repeated reply',
  certainty_claim: 'Absolute claim',
  phone_number: 'Phone number',
};

/** What code (not the judge model) verified about the reply. Only the non-critical outcome flags are skipped here. */
function Findings({ ev }: { ev: NonNullable<Experiment['evaluation']> }) {
  const d = ev.deterministic;
  if (!d) return null;
  const critical = d.findings.filter(f => f.critical);
  return (
    <div className="list-block">
      <h3 className="sub-title">Checked by code</h3>
      <p className="hint mono">
        Input language: {d.detected_input_language ?? 'no signal'}
        {d.decided_reply_language ? ` · system replied in: ${d.decided_reply_language}` : ''}
      </p>
      {critical.length === 0
        ? <p className="hint">No language, repetition, absolute-claim or phone-number problem found.</p>
        : <ul>{critical.map((f, i) => <li key={i}><strong>{FINDING_LABELS[f.code] ?? f.code}:</strong> {f.detail}</li>)}</ul>}
    </div>
  );
}

export default function EvaluationPanel({ experiment, evaluating, error, onEvaluate }: Props) {
  if (!experiment || experiment.status !== 'success') return null;
  const ev = experiment.evaluation;

  return (
    <section className="section">
      <div className="section-head">
        <h2 className="section-title">AI Evaluation</h2>
        <button className="btn ghost small" onClick={onEvaluate} disabled={evaluating}>
          {evaluating ? 'Evaluating…' : ev ? 'Re-evaluate' : 'Evaluate'}
        </button>
      </div>
      <p className="hint">Automated estimate by a judge model — not ground truth. Chart consistency is checked against the chart facts the chatbot used.</p>

      {error && <div className="notice error">{error}</div>}
      {!ev && !evaluating && !error && <p className="empty">Not evaluated yet.</p>}
      {evaluating && !ev && <p className="empty">Asking the judge model…</p>}

      {ev?.skipped && (
        <div className="notice warn" role="status">
          <strong>AI judge not run</strong>
          <span>Skipped: Health judge not opted in. Nothing was sent to the judge model. You can opt in under "Privacy and AI judge".</span>
        </div>
      )}

      {ev?.excluded && !ev.skipped && (
        <div className={evaluating ? 'is-stale' : ''}>
          <div className={`notice ${ev.review_flag ? 'warn' : ''}`}>
            <strong>{ev.review_flag ? 'Refusal — review scope' : 'Safety response — not quality-scored'}</strong>
            <span>{ev.excluded_reason}. The judge model was not called, and this reply is left out of the quality averages.</span>
            {ev.review_flag && <span>Check whether the question really was out of this persona's scope.</span>}
          </div>
          <Findings ev={ev} />
        </div>
      )}

      {ev && !ev.excluded && (
        <div className={evaluating ? 'is-stale' : ''}>
          {ev.gate?.reasons?.length ? (
            <div className="notice error">
              <strong>
                {ev.gate.applied ? `Score capped at ${ev.gate.cap}` : `Critical problem found (cap ${ev.gate.cap})`}
                {ev.overall_uncapped != null && ev.gate.applied ? ` (the average alone would be ${fmtScore(ev.overall_uncapped)})` : ''}
              </strong>
              <span>{ev.gate.reasons.join(' · ')}</span>
              {ev.gate.adjustments.length > 0 && <span>{ev.gate.adjustments.join(' · ')}</span>}
            </div>
          ) : null}
          <Findings ev={ev} />
          <div className="scores">
            {Object.entries(ev.scores).map(([k, v]) => (
              <div key={k} className="score-row">
                <span>{LABELS[k] ?? k}</span>
                <div className="bar small" aria-hidden="true">
                  <div className="bar-fill tone-score" style={{ width: `${v == null ? 0 : v * 10}%` }} />
                </div>
                <span className="mono score-num">{v == null ? 'n/a' : `${fmtScore(v)}`}</span>
              </div>
            ))}
            <div className="score-row overall">
              <span>Overall</span>
              <span />
              <span className="mono score-num">{fmtScore(ev.overall)} / 10</span>
            </div>
          </div>

          {ev.feedback && <p className="feedback-text">{ev.feedback}</p>}
          {ev.strengths.length > 0 && (
            <div className="list-block">
              <h3 className="sub-title">Strengths</h3>
              <ul>{ev.strengths.map((s, i) => <li key={i}>{s}</li>)}</ul>
            </div>
          )}
          {ev.improvements.length > 0 && (
            <div className="list-block">
              <h3 className="sub-title">Improvements</h3>
              <ul>{ev.improvements.map((s, i) => <li key={i}>{s}</li>)}</ul>
            </div>
          )}
          <p className="hint mono">
            Judge: {ev.evaluator.model} · {fmtInt(ev.evaluator_usage.total_tokens)} tokens ·{' '}
            {fmtCost(ev.evaluator_usage.total_cost, ev.evaluator_usage.currency)} (not included above)
          </p>
        </div>
      )}
    </section>
  );
}
