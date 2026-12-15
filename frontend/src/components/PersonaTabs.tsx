import type { ChatPersona, PersonaInfo } from '../types';

interface Props {
  personas: PersonaInfo[];
  active: ChatPersona;
  disabled: boolean;
  onSelect: (persona: ChatPersona) => void;
}

/** Persona picker. Each persona keeps its own conversation; switching never carries messages across. */
export default function PersonaTabs({ personas, active, disabled, onSelect }: Props) {
  return (
    <nav className="persona-tabs" role="tablist" aria-label="Persona">
      {personas.map(p => {
        const usable = p.available && p.id !== 'health';
        const why = p.id === 'health' ? (p.note ?? 'Not available for testing yet.')
          : !p.available ? 'Not connected on this deployment.' : undefined;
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
            {p.label}
            {!usable && <span className="persona-tab-note">{p.id === 'health' ? 'Unavailable' : 'Offline'}</span>}
          </button>
        );
      })}
    </nav>
  );
}
