import type { ChatPersona, PersonaInfo } from '../types';

interface Props {
  personas: PersonaInfo[];
  active: ChatPersona;
  disabled: boolean;
  onSelect: (persona: ChatPersona) => void;
}

const ICONS: Record<string, string> = {
  astrology: 'M12 3l2.4 5.1 5.6.7-4.1 3.9 1 5.5L12 15.5 7.1 18.2l1-5.5L4 8.8l5.6-.7z',
  love: 'M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10z',
  career: 'M4 18l5-6 4 3 7-9M15 6h5v5',
  health: 'M12 5v14M5 12h14',
};

function PersonaIcon({ id }: { id: string }) {
  return (
    <svg className="persona-tab-icon" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" fill="none"
         stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d={ICONS[id] ?? ICONS.astrology} />
    </svg>
  );
}

/** Persona picker. Each persona keeps its own conversation; switching never carries messages across. */
export default function PersonaTabs({ personas, active, disabled, onSelect }: Props) {
  return (
    <nav className="persona-tabs" role="tablist" aria-label="Persona">
      {personas.map(p => {
        // Availability is decided by the server (GET /models), never by the persona id: Health opens only when the
        // deployment switches it on, and the server re-checks it on every message.
        const usable = p.available;
        const why = !p.available ? (p.id === 'health' ? (p.note ?? 'Not available for testing yet.') : 'Not connected on this deployment.')
          : undefined;
        return (
          <button
            key={p.id}
            type="button"
            role="tab"
            aria-selected={active === p.id}
            className={`persona-tab ${active === p.id ? 'active' : ''}`}
            disabled={!usable || disabled}
            title={why ?? `Chat with the ${p.label} persona`}
            onClick={() => usable && onSelect(p.id as ChatPersona)}
          >
            <PersonaIcon id={p.id} />
            {p.label}
            {p.tagline && <span className="persona-tab-tagline">{p.tagline}</span>}
            {!usable && <span className="persona-tab-note">{p.id === 'health' ? 'Unavailable' : 'Offline'}</span>}
          </button>
        );
      })}
    </nav>
  );
}
