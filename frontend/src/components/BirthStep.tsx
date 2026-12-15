import { useState } from 'react';
import LocationSearch from './LocationSearch';
import type { Birth } from '../types';

interface Props {
  testerName: string;
  initial: Birth;
  sample: Birth;
  locationEnabled: boolean;
  onContinue: (birth: Birth, placeId?: string) => void;
}

/**
 * Onboarding step 2: the tester's birth details, used by the Astrology persona (the Kundli chatbot) exactly like the
 * sidebar fields, where they can still be changed later. Love and Career never receive them.
 */
export default function BirthStep({ testerName, initial, sample, locationEnabled, onContinue }: Props) {
  const [birth, setBirth] = useState<Birth>(initial);
  const [placeId, setPlaceId] = useState<string | undefined>(undefined);
  const [placeChosen, setPlaceChosen] = useState(Boolean(initial.placeLabel));
  const complete = /^\d{4}-\d{2}-\d{2}$/.test(birth.date) && /^\d{2}:\d{2}$/.test(birth.time) && placeChosen;

  return (
    <div className="login">
      <form className="login-card welcome" noValidate
        onSubmit={e => { e.preventDefault(); if (complete) onContinue(birth, placeId); }}>
        <span className="brand-mark" aria-hidden="true">◆</span>
        <h1>Hi {testerName}, your birth details</h1>
        <p className="hint">
          The Astrology persona builds a Kundli from these, exactly as for a website visitor. Love and Career do not use
          them. You can change them later in the sidebar.
        </p>
        <div className="grid2">
          <label className="field"><span>Date of birth</span>
            <input type="date" value={birth.date} required onChange={e => setBirth({ ...birth, date: e.target.value })} /></label>
          <label className="field"><span>Birth time (24h)</span>
            <input type="time" value={birth.time} required onChange={e => setBirth({ ...birth, time: e.target.value })} /></label>
        </div>
        {locationEnabled ? (
          <LocationSearch
            placeLabel={birth.placeLabel ?? ''}
            disabled={false}
            onResolved={({ latitude, longitude, placeLabel, placeId: id }) => {
              setBirth({ ...birth, latitude, longitude, placeLabel });
              setPlaceId(id);
              setPlaceChosen(true);
            }}
          />
        ) : (
          <p className="hint warn">Birthplace search is unavailable right now. You can continue with the sample chart.</p>
        )}
        <button className="btn primary" disabled={!complete}>Continue</button>
        <button className="btn ghost" type="button" onClick={() => onContinue(sample)}>
          Skip — use the sample chart (demo)
        </button>
      </form>
    </div>
  );
}
