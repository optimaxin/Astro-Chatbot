import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, randomId, session } from './api';
import type {
  Catalog, ChatPersona, Experiment, ExperimentSummary, HealthConsent, ParamKey, PersonaInfo, PlaygroundConfig, Tester,
} from './types';
import BirthStep from './components/BirthStep';
import PersonaTabs from './components/PersonaTabs';
import ConfigPanel from './components/ConfigPanel';
import ChatPanel, { type Turn } from './components/ChatPanel';
import TokenMeter from './components/TokenMeter';
import EvaluationPanel from './components/EvaluationPanel';
import FeedbackPanel from './components/FeedbackPanel';
import HistoryDrawer from './components/HistoryDrawer';
import VerificationPanel from './components/VerificationPanel';
import Welcome from './components/Welcome';
import HealthConsentModal from './components/HealthConsentModal';
import HealthLocked from './components/HealthLocked';
import { deletionNotice, healthGate } from './lib/healthConsent';
import { deliverBubbles, prefersReducedMotion, type DeliveryHandle } from './lib/bubbleDelivery';
import { bubbleTextsFor, historyFrom, loadBirth, readTheme, saveBirth } from './lib/pageHelpers';

const PARAM_KEYS: ParamKey[] = ['temperature', 'top_p', 'top_k', 'max_tokens'];
let turnSeq = 0;
const turnKey = () => `t${++turnSeq}`;

function defaultConfig(catalog: Catalog): PlaygroundConfig {
  const chatbotUp = catalog.modes.find(m => m.id === 'kundli_chatbot')?.available !== false;
  const provider = catalog.providers.find(p => p.configured) ?? catalog.providers[0];
  const model = catalog.models.find(m => m.provider === provider?.id);
  return {
    // The Kundli chatbot is what this playground exists to test, so it is the default.
    mode: chatbotUp ? 'kundli_chatbot' : 'direct_provider',
    persona: 'astrology',
    style: 'auto',
    birth: catalog.chatbot.sample_birth,
    provider: provider?.id ?? '',
    model: model?.id ?? '',
    systemPrompt: 'You are a helpful, friendly conversational assistant. Keep replies short and natural.',
    context: '',
    params: { temperature: 0.7, top_p: 0.95, top_k: 40, max_tokens: 1000 },
    enabled: { temperature: true, top_p: false, top_k: false, max_tokens: true },
    autoEvaluate: true,
    language: 'auto',
  };
}

const CHAT_PERSONAS: ChatPersona[] = ['astrology', 'love', 'career', 'health'];
const FALLBACK_PERSONAS: PersonaInfo[] = [
  { id: 'astrology', label: 'Astrology', tagline: 'Kundli & Upay', available: true },
  { id: 'love', label: 'Love', tagline: 'Relationships', available: false },
  { id: 'career', label: 'Career', tagline: 'Professional Growth', available: false },
  { id: 'health', label: 'Health', tagline: 'Wellness & Education', available: false, note: 'Not available for testing yet.' },
];

interface Thread { conversationId: string; turns: Turn[] }
/** One independent conversation per persona: switching persona never moves messages, memory or sessions across. */
const freshThreads = (): Record<ChatPersona, Thread> =>
  Object.fromEntries(CHAT_PERSONAS.map((p): [ChatPersona, Thread] => [p, { conversationId: randomId(`c${p.slice(0, 3)}`), turns: [] }])) as
    unknown as Record<ChatPersona, Thread>;

const PERSONA_STATUS_TAGS = new Set(['refused', 'emergency', 'redirect', 'clarify', 'blocked', 'unavailable']);

export default function App() {
  const [tester, setTester] = useState<Tester | null | undefined>(undefined); // undefined = still checking
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [config, setConfig] = useState<PlaygroundConfig | null>(null);
  const [fatal, setFatal] = useState('');
  const [threads, setThreads] = useState<Record<ChatPersona, Thread>>(freshThreads);
  const [birthDone, setBirthDone] = useState(false);
  const [experiments, setExperiments] = useState<Record<number, Experiment>>({});
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [evaluatingId, setEvaluatingId] = useState<number | null>(null);
  const [evalError, setEvalError] = useState('');
  const [historyOpen, setHistoryOpen] = useState(false);
  const [history, setHistory] = useState<ExperimentSummary[]>([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [theme, setTheme] = useState(readTheme);
  const [pacing, setPacing] = useState(false);
  // Health consent: loaded when the Health tab is first used; the server re-checks it on every Health message.
  const [consent, setConsent] = useState<HealthConsent | null>(null);
  const [consentLoadFailed, setConsentLoadFailed] = useState(false);
  const [consentDeclined, setConsentDeclined] = useState(false);
  const [consentReview, setConsentReview] = useState(false);
  const [consentBusy, setConsentBusy] = useState(false);
  const [consentError, setConsentError] = useState('');
  const [deleteNotice, setDeleteNotice] = useState<{ complete: boolean; message: string } | null>(null);
  const deliveryRef = useRef<DeliveryHandle | null>(null);

  useEffect(() => () => deliveryRef.current?.cancel(), []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem('playground.theme', theme); } catch { /* ignore */ }
  }, [theme]);

  const reset = useCallback(() => {
    setCatalog(null);
    setConfig(null);
    setThreads(freshThreads());
    setBirthDone(false);
    setExperiments({});
    setSelectedId(null);
    setHistory([]);
    setFatal('');
    setEvalError('');
    setConsent(null);
    setConsentLoadFailed(false);
    setConsentDeclined(false);
    setConsentReview(false);
    setConsentError('');
    setDeleteNotice(null);
  }, []);

  const persona: ChatPersona = config?.persona ?? 'astrology';
  const turns = threads[persona].turns;
  const setTurnsFor = useCallback((p: ChatPersona, update: (prev: Turn[]) => Turn[]) => {
    setThreads(prev => ({ ...prev, [p]: { ...prev[p], turns: update(prev[p].turns) } }));
  }, []);

  // A 401 anywhere means the server-side session is gone: ask for the name again.
  const handleAuthError = useCallback((err: unknown) => {
    if (err instanceof ApiError && err.status === 401) {
      reset();
      setTester(null);
      return true;
    }
    return false;
  }, [reset]);

  // On load (and on every refresh) the server tells us whether this browser session already has a tester.
  useEffect(() => {
    session.current().then(setTester).catch(() => setTester(null));
  }, []);

  useEffect(() => {
    if (!tester) return;
    api.models()
      .then(c => {
        setCatalog(c);
        const saved = loadBirth(tester.session_id);
        setBirthDone(Boolean(saved));
        setConfig(prev => prev ?? { ...defaultConfig(c), ...(saved ? { birth: saved.birth, placeId: saved.placeId } : {}) });
      })
      .catch(err => { if (!handleAuthError(err)) setFatal(err.message); });
  }, [tester, handleAuthError]);

  const healthSelected = Boolean(tester && config?.persona === 'health');
  useEffect(() => {
    if (!healthSelected || consent || consentLoadFailed) return;
    api.health.consent().then(setConsent).catch(err => { if (!handleAuthError(err)) setConsentLoadFailed(true); });
  }, [healthSelected, consent, consentLoadFailed, handleAuthError]);

  const acceptConsent = async (judgeOptIn: boolean) => {
    if (!consent) return;
    setConsentBusy(true);
    setConsentError('');
    try {
      setConsent(await api.health.accept(consent.version, judgeOptIn));
      setConsentReview(false);
      setConsentDeclined(false);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'health_consent_version_mismatch') {
        setConsent(null); // the text changed under us: reload it and ask again
        setConsentError('The consent text was updated. Please read it again.');
      } else if (!handleAuthError(err)) {
        setConsentError(err instanceof Error ? err.message : 'Could not save your choice.');
      }
    } finally {
      setConsentBusy(false);
    }
  };

  const remember = (e: Experiment) => setExperiments(prev => ({ ...prev, [e.id]: e }));
  const selected = selectedId != null ? experiments[selectedId] ?? null : null;

  const runEvaluation = useCallback(async (id: number) => {
    setEvaluatingId(id);
    setEvalError('');
    try {
      remember(await api.evaluate(id));
    } catch (err) {
      if (!handleAuthError(err)) setEvalError(err instanceof Error ? err.message : 'Evaluation failed.');
    } finally {
      setEvaluatingId(null);
    }
  }, [handleAuthError]);

  const send = async (message: string) => {
    if (!config) return;
    // Captured now: the reply belongs to the persona it was sent to, even if the tester switches meanwhile.
    const target = config.persona;
    const thread = threads[target];
    const kundli = target === 'astrology' && config.mode === 'kundli_chatbot';
    const personaApi = target === 'love' || target === 'career' || target === 'health';
    const params = Object.fromEntries(
      PARAM_KEYS.filter(k => config.enabled[k]).map(k => [k, config.params[k]]),
    ) as Partial<Record<ParamKey, number>>;
    const history = historyFrom(thread.turns);
    setTurnsFor(target, prev => [...prev, { key: turnKey(), role: 'user', content: message }]);
    setLoading(true);
    setEvalError('');
    setDeleteNotice(null);
    // A new message while the previous reply is still revealing its bubbles: show the rest of it at once.
    deliveryRef.current?.flush();
    try {
      const base = { message, request_id: randomId('r'), conversation_id: thread.conversationId };
      const exp = await api.chat(personaApi
        ? { ...base, mode: 'persona_chat', persona: target, language: config.language }
        : kundli
        ? { ...base, mode: 'kundli_chatbot', style: config.style === 'auto' ? null : config.style, birth: config.birth }
        : {
          ...base, mode: 'direct_provider', provider: config.provider, model: config.model,
          system_prompt: config.systemPrompt || undefined, context: config.context || undefined, history, params,
        });
      remember(exp);
      setSelectedId(exp.id);
      if (exp.status === 'success') {
        const turnId = randomId('tg');
        // `let`, not `const`: a one-bubble reply finishes synchronously, before deliverBubbles has returned.
        let handle: DeliveryHandle | null = null;
        const outcome = exp.metadata?.persona?.status;
        const tag = outcome && PERSONA_STATUS_TAGS.has(outcome) ? outcome : undefined;
        let tagged = false;
        handle = deliverBubbles(bubbleTextsFor(exp), {
          onShow: text => {
            const first = !tagged;
            tagged = true;
            setTurnsFor(target, prev => [...prev, {
              key: turnKey(), role: 'assistant', content: text, experimentId: exp.id, turnId, tag: first ? tag : undefined,
            }]);
          },
          onTyping: setPacing,
          onDone: () => { if (deliveryRef.current === handle) deliveryRef.current = null; },
        }, { reducedMotion: prefersReducedMotion() });
        if (!handle.finished) deliveryRef.current = handle;
        const suggested = exp.metadata?.persona?.redirect_to;
        if (suggested && suggested !== target) {
          const info = (catalog?.personas ?? FALLBACK_PERSONAS).find(p => p.id === suggested);
          setTurnsFor(target, prev => [...prev, {
            key: turnKey(), role: 'notice', content: info?.available
              ? `The persona suggests ${info.label} for this question. Switch with the tabs above — it starts its own conversation; nothing from here is carried over.`
              : 'The persona suggests a different persona that is not available in this playground.',
          }]);
        }
      } else {
        setTurnsFor(target, prev => [...prev, { key: turnKey(), role: 'error', content: `Generation failed — ${exp.error}`, experimentId: exp.id }]);
      }
      if (exp.status === 'success' && config.autoEvaluate) void runEvaluation(exp.id);
    } catch (err) {
      if (!handleAuthError(err)) {
        const text = err instanceof Error ? err.message : 'Request failed.';
        setTurnsFor(target, prev => [...prev, { key: turnKey(), role: 'error', content: text }]);
        // The server says consent is missing or the version moved on: show the consent again.
        if (err instanceof ApiError && err.code === 'health_consent_required') {
          setConsent(prev => (prev ? { ...prev, accepted: false } : prev));
          setConsentDeclined(false);
        }
      }
    } finally {
      setLoading(false);
    }
  };

  // Starts over in the CURRENT persona only; the other personas' conversations are untouched.
  const newConversation = useCallback(() => {
    deliveryRef.current?.cancel();
    deliveryRef.current = null;
    setPacing(false);
    setThreads(prev => ({ ...prev, [persona]: { conversationId: randomId(`c${persona.slice(0, 3)}`), turns: [] } }));
    setSelectedId(null);
    setEvalError('');
    setDeleteNotice(null);
  }, [persona]);

  // Erases the current Health conversation on the server (Playground rows + the AI service's copy), then clears it here.
  // If the AI service could not confirm, the conversation id is kept so pressing delete again retries.
  const deleteHealthConversation = useCallback(async () => {
    const thread = threads.health;
    deliveryRef.current?.cancel();
    deliveryRef.current = null;
    setPacing(false);
    try {
      const result = await api.health.deleteConversation(thread.conversationId);
      const notice = deletionNotice(result);
      const ids = new Set(thread.turns.map(t => t.experimentId).filter((id): id is number => id != null));
      setExperiments(prev => Object.fromEntries(Object.entries(prev).filter(([id]) => !ids.has(Number(id)))));
      setHistory(prev => prev.filter(h => !ids.has(h.id)));
      setSelectedId(prev => (prev != null && ids.has(prev) ? null : prev));
      setThreads(prev => ({
        ...prev, health: { conversationId: notice.complete ? randomId('che') : thread.conversationId, turns: [] },
      }));
      setDeleteNotice(notice);
    } catch (err) {
      if (!handleAuthError(err)) {
        setDeleteNotice({ complete: false, message: err instanceof Error ? err.message : 'Could not delete the conversation.' });
      }
    }
  }, [threads.health, handleAuthError]);

  const switchPersona = useCallback((next: ChatPersona) => {
    if (!config || next === config.persona) return;
    // Finish revealing the current reply into its own thread, then show the other persona's own conversation.
    deliveryRef.current?.flush();
    setSelectedId(null);
    setEvalError('');
    setDeleteNotice(null);
    setConfig({ ...config, persona: next, mode: next === 'astrology' ? 'kundli_chatbot' : 'persona_chat' });
  }, [config]);

  const openHistory = useCallback(async () => {
    setHistoryOpen(true);
    setHistoryLoading(true);
    try {
      setHistory(await api.experiments());
    } catch (err) {
      handleAuthError(err);
    } finally {
      setHistoryLoading(false);
    }
  }, [handleAuthError]);

  const reopen = async (id: number) => {
    try {
      deliveryRef.current?.cancel();
      deliveryRef.current = null;
      setPacing(false);
      const exp = await api.experiment(id);
      remember(exp);
      const prior = exp.mode === 'direct_provider'
        ? (exp.effective_request?.messages ?? []).slice(0, -1).filter(m => m.role !== 'system')
        : [];
      const turnId = randomId('tg');
      const reopened: ChatPersona = exp.mode === 'persona_chat'
        ? (exp.model_requested === 'career' ? 'career' : exp.model_requested === 'health' ? 'health' : 'love')
        : 'astrology';
      // A reopened past exchange is shown read-only in a NEW conversation of its persona, so a follow-up never
      // silently continues a different conversation's memory.
      setThreads(prev => ({ ...prev, [reopened]: { conversationId: randomId(`c${reopened.slice(0, 3)}`), turns: [] } }));
      setTurnsFor(reopened, () => [
        ...prior.map(m => ({ key: turnKey(), role: m.role as 'user' | 'assistant', content: m.content })),
        { key: turnKey(), role: 'user', content: exp.user_prompt },
        // Reopening shows every bubble of a past reply at once — the staggered
        // reveal only ever plays for a reply as it first arrives (send(), above).
        ...(exp.status === 'success'
          ? bubbleTextsFor(exp).map(text => ({ key: turnKey(), role: 'assistant' as const, content: text, experimentId: exp.id, turnId }))
          : [{ key: turnKey(), role: 'error' as const, content: `Generation failed — ${exp.error}`, experimentId: exp.id }]),
      ]);
      setSelectedId(exp.id);
      setConfig(prev => prev && (exp.mode === 'persona_chat'
        ? { ...prev, mode: 'persona_chat', persona: reopened }
        : exp.mode === 'kundli_chatbot'
        ? {
          ...prev, mode: 'kundli_chatbot', persona: 'astrology',
          style: exp.params?.response_style ?? 'auto',
          birth: exp.effective_request?.birth ?? prev.birth,
        }
        : {
          ...prev, mode: 'direct_provider', provider: exp.provider, model: exp.model,
          systemPrompt: exp.system_prompt ?? '', context: exp.context ?? '',
          params: { ...prev.params, ...(exp.params ?? {}) } as Record<ParamKey, number>,
          enabled: Object.fromEntries(PARAM_KEYS.map(k => [k, exp.params?.[k] != null])) as Record<ParamKey, boolean>,
        }));
      setHistoryOpen(false);
    } catch (err) {
      handleAuthError(err);
    }
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setHistoryOpen(false);
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'n') { e.preventDefault(); newConversation(); }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === 'h') { e.preventDefault(); void openHistory(); }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [newConversation, openHistory]);

  const saveFeedback = async (rating: 'good' | 'bad' | null, feedback: string, edited: string) => {
    if (!selected) return;
    remember(await api.feedback(selected.id, rating, feedback, edited));
  };

  const changeTester = async () => {
    try { await session.end(); } catch { /* the cookie is dropped either way */ }
    reset();
    setTester(null);
  };

  if (tester === undefined) return <p className="empty center">Loading…</p>;
  if (tester === null) {
    return <Welcome onStart={async name => { setTester(await session.start(name)); }} />;
  }
  if (catalog && config && !birthDone) {
    const sample = catalog.chatbot.sample_birth;
    return (
      <BirthStep
        testerName={tester.tester_name}
        initial={{ ...sample, date: '', time: '', placeLabel: '' }}
        sample={sample}
        locationEnabled={Boolean(catalog.location?.enabled)}
        onContinue={(birth, placeId) => {
          saveBirth(tester.session_id, birth, placeId);
          setConfig({ ...config, birth, placeId });
          setBirthDone(true);
        }}
      />
    );
  }
  const personas = catalog?.personas ?? FALLBACK_PERSONAS;
  const personaLabel = personas.find(p => p.id === persona)?.label ?? 'Assistant';
  const gate = healthGate(persona, consent, consentDeclined, consentLoadFailed);

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">◆</span>
          <h1>AI Model Playground</h1>
          <span className="chip">testing</span>
        </div>
        <div className="toolbar-actions">
          <span className="tester-badge" title={`Session ${tester.session_id}`}>Testing as <strong>{tester.tester_name}</strong></span>
          <button className="btn ghost" onClick={() => void changeTester()} title="Start again as a different tester">Change</button>
          <button className="btn ghost" onClick={() => void openHistory()} title="Ctrl+Shift+H">History</button>
          <button className="btn ghost" onClick={() => setTheme(t => (t === 'dark' ? 'light' : 'dark'))}
            aria-label="Toggle theme">{theme === 'dark' ? '☀' : '☾'}</button>
        </div>
      </header>

      {fatal && <div className="notice error banner">{fatal}</div>}
      {!catalog || !config ? (
        !fatal && <p className="empty center">Loading models…</p>
      ) : (
        <>
        <PersonaTabs personas={personas} active={persona} disabled={loading} onSelect={switchPersona} />
        <div className="layout">
          <ConfigPanel catalog={catalog} config={config} onChange={setConfig} disabled={loading} onAuthError={handleAuthError} />
          {gate !== 'open' ? (
            <HealthLocked gate={gate} onReview={() => { setConsentDeclined(false); setConsentLoadFailed(false); }} />
          ) : (
          <ChatPanel
            turns={turns}
            loading={loading}
            pacing={pacing}
            selectedId={selectedId}
            selected={selected}
            mode={config.mode}
            persona={persona}
            personaLabel={personaLabel}
            onSelect={id => { setSelectedId(id); setEvalError(''); }}
            onSend={send}
            onNewConversation={newConversation}
            language={config.language}
            onLanguageChange={language => setConfig({ ...config, language })}
            onDeleteConversation={deleteHealthConversation}
            deleteNotice={deleteNotice}
            onReviewConsent={() => { setConsentError(''); setConsentReview(true); }}
          />
          )}
          <aside className="panel side" aria-label="Metrics">
            <TokenMeter experiment={selected} loading={loading} />
            <EvaluationPanel
              experiment={selected}
              evaluating={evaluatingId != null && evaluatingId === selectedId}
              error={evalError}
              onEvaluate={() => selected && void runEvaluation(selected.id)}
            />
            <VerificationPanel experiment={selected} />
            <FeedbackPanel experiment={selected} onSave={saveFeedback} />
          </aside>
        </div>
        </>
      )}

      {consent && (gate === 'consent' || (consentReview && persona === 'health')) && (
        <HealthConsentModal
          consent={consent} busy={consentBusy} error={consentError}
          onAccept={judge => void acceptConsent(judge)}
          onDecline={() => { setConsentReview(false); if (!consent.accepted) setConsentDeclined(true); }}
        />
      )}
      <HistoryDrawer open={historyOpen} items={history} loading={historyLoading}
        onClose={() => setHistoryOpen(false)} onOpen={id => void reopen(id)} />
      <footer className="privacy">
        Your name, prompts, generated responses and testing metrics are recorded for internal evaluation.
        Do not enter personal, confidential or customer data.
      </footer>
    </div>
  );
}
