// Pure helpers for the playground page (conversation shaping, per-tab birth storage, theme).
import type { Turn } from '../components/ChatPanel';
import type { Birth, ChatTurn, Experiment } from '../types';

// A multi-bubble reply is several consecutive Turn entries sharing one turnId;
// rejoin them into one logical message before building conversation history.
export function collapseBubbles(turns: Turn[]): Turn[] {
  const out: Turn[] = [];
  for (const t of turns) {
    const last = out[out.length - 1];
    if (t.role === 'assistant' && last?.role === 'assistant' && last.turnId && t.turnId === last.turnId) {
      out[out.length - 1] = { ...last, content: `${last.content}\n\n${t.content}` };
    } else {
      out.push(t);
    }
  }
  return out;
}

// Only answered exchanges are sent back as history; a failed turn never reached the model.
export function historyFrom(turns: Turn[]): ChatTurn[] {
  const collapsed = collapseBubbles(turns);
  const out: ChatTurn[] = [];
  collapsed.forEach((t, i) => {
    const next = collapsed[i + 1];
    if (t.role === 'user' && next?.role === 'assistant') {
      out.push({ role: 'user', content: t.content }, { role: 'assistant', content: next.content });
    }
  });
  return out;
}

/** The chatbot's own pre-split bubbles (ai-core's `messages`), falling back to one bubble. Direct-model replies are always one bubble. */
export function bubbleTextsFor(exp: Experiment): string[] {
  if (exp.mode === 'kundli_chatbot') {
    const msgs = exp.metadata?.ai_core?.messages;
    if (msgs && msgs.length) return msgs;
  }
  return [exp.response ?? ''];
}


// Birth details from onboarding, kept for this browser tab and this tester session only.
const birthKey = (sessionId: string) => `playground.birth.${sessionId}`;
export function loadBirth(sessionId: string): { birth: Birth; placeId?: string } | null {
  try {
    const raw = sessionStorage.getItem(birthKey(sessionId));
    return raw ? JSON.parse(raw) : null;
  } catch { return null; }
}
export function saveBirth(sessionId: string, birth: Birth, placeId?: string) {
  try { sessionStorage.setItem(birthKey(sessionId), JSON.stringify({ birth, placeId })); } catch { /* storage unavailable */ }
}

export function readTheme(): 'light' | 'dark' {
  try {
    const saved = localStorage.getItem('playground.theme');
    if (saved === 'light' || saved === 'dark') return saved;
  } catch { /* storage unavailable */ }
  return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

