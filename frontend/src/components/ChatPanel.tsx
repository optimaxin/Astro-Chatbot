import { useEffect, useRef, useState } from 'react';
import type { ChatPersona, Experiment, Mode, ReplyLanguage } from '../types';

export interface Turn {
  key: string;
  role: 'user' | 'assistant' | 'error' | 'notice';
  content: string;
  /** Persona outcome worth flagging on the bubble (refused, emergency, redirect, ...). */
  tag?: string;
  experimentId?: number;
  /** Groups the bubbles of one multi-bubble reply together (same experiment, several Turn entries). */
  turnId?: string;
}

interface Props {
  turns: Turn[];
  loading: boolean;
  /** A reply's own bubbles are still being revealed one at a time (separate from `loading`, which ends once the server responds). */
  pacing: boolean;
  selectedId: number | null;
  selected: Experiment | null;
  mode: Mode;
  persona: ChatPersona;
  personaLabel: string;
  onSelect: (experimentId: number) => void;
  onSend: (message: string) => void;
  onNewConversation: () => void;
  /** Love / Career only: an explicit reply language ('auto' follows the message). */
  language: ReplyLanguage;
  onLanguageChange: (language: ReplyLanguage) => void;
  /** Health only: erase this conversation everywhere it is stored (the parent calls the API and clears local state). */
  onDeleteConversation?: () => Promise<void>;
  /** Health only: result of the last delete, shown until the next one. */
  deleteNotice?: { complete: boolean; message: string } | null;
  /** Health only: reopen the consent (also where the optional AI-judge choice lives). */
  onReviewConsent?: () => void;
}

export default function ChatPanel({
  turns, loading, pacing, selectedId, selected, mode, persona, personaLabel, onSelect, onSend, onNewConversation, language, onLanguageChange,
  onDeleteConversation, deleteNotice, onReviewConsent,
}: Props) {
  const [draft, setDraft] = useState('');
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [showRequest, setShowRequest] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' });
  }, [turns, loading, pacing]);

  const send = () => {
    const text = draft.trim();
    if (!text || loading) return;
    onSend(text);
    setDraft('');
    inputRef.current?.focus();
  };

  return (
    <main className="panel chat" aria-label="Chat test area">
      <div className="chat-toolbar">
        <span className="section-title">Conversation · {personaLabel}</span>
        <div className="toolbar-actions">
          {mode === 'persona_chat' && (
            <label className="lang-select" title="Reply language: Auto follows the language you write in">
              <span>Reply language</span>
              <select value={language} onChange={e => onLanguageChange(e.target.value as ReplyLanguage)} disabled={loading}>
                <option value="auto">Auto</option>
                <option value="en">English</option>
                <option value="hinglish">Hinglish</option>
                <option value="hi">Hindi</option>
              </select>
            </label>
          )}
          <button className="btn ghost" onClick={() => setShowRequest(s => !s)} disabled={!selected}>
            {showRequest ? 'Hide request' : 'Inspect request'}
          </button>
          <button className="btn ghost" onClick={onNewConversation} disabled={loading} title="Ctrl+Shift+N">
            New conversation
          </button>
          {persona === 'health' && onDeleteConversation && (
            <button className="btn ghost danger" onClick={() => setConfirmingDelete(true)} disabled={loading || deleting || confirmingDelete}>
              Delete this Health conversation
            </button>
          )}
        </div>
      </div>

      {persona === 'health' && confirmingDelete && onDeleteConversation && (
        <div className="notice warn delete-confirm" role="alertdialog" aria-label="Confirm deleting this Health conversation">
          <strong>Delete this Health conversation?</strong>
          <span>Its messages and replies are erased from the Playground and the AI service is asked to delete its copy. This cannot be undone.</span>
          <div className="modal-actions">
            <button className="btn ghost small" onClick={() => setConfirmingDelete(false)} disabled={deleting}>Cancel</button>
            <button className="btn primary small" disabled={deleting} onClick={async () => {
              setDeleting(true);
              try { await onDeleteConversation(); } finally { setDeleting(false); setConfirmingDelete(false); }
            }}>{deleting ? 'Deleting…' : 'Delete'}</button>
          </div>
        </div>
      )}
      {persona === 'health' && deleteNotice && (
        <div className={`notice ${deleteNotice.complete ? '' : 'error'}`} role="status">{deleteNotice.message}</div>
      )}

      {showRequest && selected?.effective_request && (
        <div className="inspector">
          <div className="inspector-head mono">
            #{selected.id} ·{' '}
            {selected.effective_request.mode === 'kundli_chatbot'
              ? `${selected.effective_request.endpoint ?? 'POST /chat'} (Kundli chatbot) · answered by ${selected.provider} / ${selected.model}`
              : selected.effective_request.mode === 'persona_chat'
                ? `${selected.effective_request.endpoint ?? 'POST /api/v1/personas/chat'} · ${selected.effective_request.persona} persona`
                : `${selected.provider} · ${selected.effective_request.model}`}
          </div>
          {(selected.effective_request.params_ignored?.length ?? 0) > 0 && (
            <p className="hint warn">
              Not sent (unsupported by provider): {selected.effective_request.params_ignored!.join(', ')}
            </p>
          )}
          <pre className="mono">
            {JSON.stringify(
              selected.effective_request.mode === 'kundli_chatbot'
                ? {
                  response_style: selected.effective_request.response_style,
                  birth: selected.effective_request.birth,
                  messages: selected.effective_request.messages,
                  note: 'The chatbot adds its own system instructions, chart data, knowledge and memory.',
                }
                : selected.effective_request.mode === 'persona_chat'
                  ? {
                    persona: selected.effective_request.persona,
                    language: selected.effective_request.language,
                    messages: selected.effective_request.messages,
                    note: 'The persona adds its own instructions, safety policy and conversation memory. Sent by the playground server with a short-lived tester sign-in; your browser never talks to the AI service.',
                  }
                  : { params: selected.effective_request.params_sent, messages: selected.effective_request.messages },
              null,
              2,
            )}
          </pre>
        </div>
      )}

      {persona === 'health' && (
        <div className="notice health-banner" role="note">
          <strong>General health information, not medical advice.</strong>
          <span>
            It cannot diagnose or prescribe. In an emergency call <b>112</b> or go to the nearest emergency department.
            Chats are stored (redacted) for evaluation: use made-up details only.
          </span>
          {onReviewConsent && <button className="btn ghost small" onClick={onReviewConsent}>Privacy and AI judge</button>}
        </div>
      )}

      <div className="messages" ref={listRef}>
        {turns.length === 0 && (
          <div className="empty-chat">
            <p className="empty-title">
              {mode === 'persona_chat' ? `Test the ${personaLabel} persona` : mode === 'kundli_chatbot' ? 'Test the Kundli chatbot' : 'Start an experiment'}
            </p>
            <p className="empty">
              {mode === 'persona_chat'
                ? (persona === 'love'
                  ? 'Ask about a relationship, as a real user would — in English, Hindi or Hinglish.'
                  : persona === 'health'
                    ? 'Ask about sleep, food, exercise, a lab report or a symptom, as a real user would — in English, Hindi or Hinglish.'
                    : 'Ask about a job, interview or workplace situation, as a real user would — in English, Hindi or Hinglish.')
                : mode === 'kundli_chatbot'
                  ? 'Check the birth details on the left, then ask a question as a website visitor would.'
                  : 'Pick a model, adjust the prompt on the left, and send a message.'}
            </p>
          </div>
        )}
        {turns.map(t => {
          const clickable = t.experimentId != null && t.role !== 'user';
          return (
            <div key={t.key} className={`msg msg-${t.role}`}>
              <div className="msg-meta">
                {t.role === 'user' ? 'User' : t.role === 'assistant' ? personaLabel : t.role === 'notice' ? 'Note' : 'Error'}
                {t.experimentId != null && t.role !== 'user' && <span className="mono"> · #{t.experimentId}</span>}
                {t.tag && <span className={`chip tag-${t.tag}`}>{t.tag.replace('_', ' ')}</span>}
              </div>
              <div
                className={`bubble ${clickable ? 'clickable' : ''} ${selectedId === t.experimentId && clickable ? 'selected' : ''}`}
                onClick={clickable ? () => onSelect(t.experimentId!) : undefined}
                role={clickable ? 'button' : undefined}
                tabIndex={clickable ? 0 : undefined}
                onKeyDown={clickable ? e => { if (e.key === 'Enter') onSelect(t.experimentId!); } : undefined}
              >
                {t.content}
              </div>
            </div>
          );
        })}
        {(loading || pacing) && (
          <div className="msg msg-assistant">
            <div className="msg-meta">{personaLabel}</div>
            <div className="bubble typing" aria-label={loading ? 'Generating' : 'Typing'}><span /><span /><span /></div>
          </div>
        )}
      </div>

      <div className="composer">
        <textarea
          ref={inputRef}
          value={draft}
          rows={2}
          placeholder="Type your message…  (Enter to send, Shift+Enter for a new line)"
          onChange={e => setDraft(e.target.value)}
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              send();
            }
          }}
          disabled={loading}
        />
        <button className="btn primary send" onClick={send} disabled={loading || !draft.trim()} aria-label="Send">
          {loading ? '…' : '➤'}
        </button>
      </div>
    </main>
  );
}
