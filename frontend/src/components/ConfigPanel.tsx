import LocationSearch from './LocationSearch';
import ReferenceKundli from './ReferenceKundli';
import type { Catalog, ChatPersona, PlaygroundConfig } from '../types';

interface Props {
  catalog: Catalog;
  config: PlaygroundConfig;
  onChange: (next: PlaygroundConfig) => void;
  disabled: boolean;
  onAuthError: (err: unknown) => boolean;
}

export default function ConfigPanel({ catalog, config, onChange, disabled, onAuthError }: Props) {
  const set = (patch: Partial<PlaygroundConfig>) => onChange({ ...config, ...patch });
  const chatbotUp = catalog.modes.find(m => m.id === 'kundli_chatbot')?.available !== false;
  const persona = config.persona;

  return (
    <aside className="panel config" aria-label="Test configuration">
      {persona === 'astrology' ? (
        <>
          <section className="section">
            <h2 className="section-title">Astrology · Kundli Chatbot</h2>
            {!chatbotUp && <p className="hint warn">The Kundli chatbot is not connected on this deployment.</p>}
          </section>
          <KundliSettings catalog={catalog} config={config} set={set} disabled={disabled} onAuthError={onAuthError} />
        </>
      ) : (
        <PersonaSettings persona={persona} />
      )}

      <section className="section">
        <label className="toggle">
          <input type="checkbox" checked={config.autoEvaluate} onChange={e => set({ autoEvaluate: e.target.checked })} />
          <span>Run AI evaluation after each response</span>
        </label>
      </section>
    </aside>
  );
}

type SectionProps = {
  catalog: Catalog; config: PlaygroundConfig; set: (p: Partial<PlaygroundConfig>) => void; disabled: boolean;
  onAuthError: (err: unknown) => boolean;
};

function KundliSettings({ catalog, config, set, disabled, onAuthError }: SectionProps) {
  const birth = config.birth;
  const setBirth = (patch: Partial<typeof birth>) => set({ birth: { ...birth, ...patch } });
  return (
    <>
      <section className="section">
        <h2 className="section-title">Kundli Chatbot</h2>
        <div className="notice">
          <strong>Testing the real chatbot</strong>
          <span>
            Your messages go to the same Kundli chatbot the website uses, with its own chart data, knowledge base,
            instructions and conversation memory. Nothing is bypassed or re-generated here.
          </span>
        </div>
        <label className="field">
          <span>Reply style</span>
          <select value={config.style} onChange={e => set({ style: e.target.value })} disabled={disabled}>
            <option value="auto">Automatic (as on the website)</option>
            {catalog.chatbot.styles.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
        <p className="hint">Automatic follows the language you write in.</p>
      </section>

      <section className="section">
        <h2 className="section-title">Birth details</h2>
        <p className="hint">The chatbot builds the Kundli from these, exactly as for a website visitor.</p>
        <div className="grid2">
          <label className="field"><span>Date of birth</span>
            <input type="date" value={birth.date} disabled={disabled} onChange={e => setBirth({ date: e.target.value })} /></label>
          <label className="field"><span>Time (24h)</span>
            <input type="time" value={birth.time} disabled={disabled} onChange={e => setBirth({ time: e.target.value })} /></label>
        </div>
        {catalog.location?.enabled ? (
          <LocationSearch
            placeLabel={birth.placeLabel ?? ''}
            disabled={disabled}
            onResolved={({ latitude, longitude, placeLabel, placeId }) =>
              set({ birth: { ...birth, latitude, longitude, placeLabel }, placeId })}
          />
        ) : (
          <p className="hint warn">Birth location search is currently unavailable. Please try again later.</p>
        )}
        <button className="btn small" type="button" disabled={disabled} onClick={() => set({ birth: catalog.chatbot.sample_birth, placeId: undefined })}>
          Use sample chart (demo)
        </button>
      </section>

      <ReferenceKundli
        birth={birth}
        placeId={config.placeId}
        disabled={disabled}
        onAuthError={onAuthError}
        onChanged={chart => { if (chart) set({ birth: { ...birth, timezoneOffsetMinutes: chart.birth.timezoneOffsetMinutes } }); }}
      />
    </>
  );
}

const PERSONA_TEXT: Record<Exclude<ChatPersona, 'astrology'>, { title: string; scope: string; boundaries: string }> = {
  love: {
    title: 'Love persona',
    scope: 'Relationships, dating, marriage, breakups and communication with a partner.',
    boundaries: 'It will not tell you to stay or leave, help manipulate or track a partner, read birth charts, or give medical or legal advice.',
  },
  career: {
    title: 'Career persona',
    scope: 'Jobs, interviews, resumes, salary talks, workplace situations and career moves.',
    boundaries: 'It will not guarantee outcomes, invent credentials, give legal or investment advice, or act as a general coding assistant.',
  },
  health: {
    title: 'Health persona',
    scope: 'General health education, nutrition, fitness, sleep, preventive wellness, understanding reports and medicines in general terms, and supportive wellbeing.',
    boundaries: 'It will not diagnose, prescribe, start, stop or change a medicine or dose, or replace a doctor. Pregnancy, infant and child health questions and extreme diets are referred to a clinician. For an emergency call 112.',
  },
};

function PersonaSettings({ persona }: { persona: Exclude<ChatPersona, 'astrology'> }) {
  const t = PERSONA_TEXT[persona];
  return (
    <section className="section">
      <h2 className="section-title">{t.title}</h2>
      <div className="notice">
        <strong>Testing the real persona</strong>
        <span>{t.scope}</span>
      </div>
      <p className="hint">{t.boundaries}</p>
      <p className="hint">
        This persona keeps its own conversation memory, separate from Astrology and the other personas. Your birth
        details are not sent. It replies in the language you write in. Emergencies and unsafe requests get a safety
        reply instead of advice: that is expected behaviour worth rating.
      </p>
      {persona === 'health' && (
        <p className="hint">
          Please use made-up or non-identifying details. Every message and reply in this playground is stored for
          evaluation, so do not type real medical records, names or phone numbers.
        </p>
      )}
    </section>
  );
}
