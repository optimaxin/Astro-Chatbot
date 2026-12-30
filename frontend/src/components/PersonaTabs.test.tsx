// Server-rendered markup checks (the frontend test setup has no DOM): all four personas appear with their descriptors,
// and Health with available=false is a disabled, labelled tab that cannot be selected.
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { PersonaInfo } from '../types';
import PersonaTabs from './PersonaTabs';

const personas: PersonaInfo[] = [
  { id: 'astrology', label: 'Astrology', tagline: 'Kundli & Upay', available: true },
  { id: 'love', label: 'Love', tagline: 'Relationships', available: true },
  { id: 'career', label: 'Career', tagline: 'Professional Growth', available: true },
  { id: 'health', label: 'Health', tagline: 'Wellness & Education', available: false, note: 'Not available for testing yet.' },
];
const noop = () => undefined;
const render = (list = personas) => renderToStaticMarkup(<PersonaTabs personas={list} active="astrology" disabled={false} onSelect={noop} />);

describe('PersonaTabs', () => {
  it('shows all four personas with their descriptors and an icon each', () => {
    const html = render();
    for (const text of ['Astrology', 'Kundli &amp; Upay', 'Love', 'Relationships', 'Career', 'Professional Growth', 'Health',
      'Wellness &amp; Education']) expect(html).toContain(text);
    expect(html.match(/persona-tab-icon/g)).toHaveLength(4);
  });

  it('renders an unavailable Health as a disabled tab with the server note, never as selectable', () => {
    const html = render();
    const health = html.split('<button').find((b) => b.includes('>Health<') || b.includes('Health<'))!;
    expect(health).toContain('disabled');
    expect(health).toContain('Not available for testing yet.');
    expect(health).toContain('Unavailable');
  });

  it('makes Health selectable only when the server says it is available', () => {
    const open = render(personas.map((p) => (p.id === 'health' ? { ...p, available: true, note: undefined } : p)));
    const health = open.split('<button').find((b) => b.includes('Wellness'))!;
    expect(health).not.toContain('disabled');
    expect(health).not.toContain('Unavailable');
  });

  it('still renders for an older server that sends no tagline', () => {
    const html = render(personas.map(({ tagline: _t, ...rest }) => rest as PersonaInfo));
    expect(html).toContain('Astrology');
    expect(html).not.toContain('persona-tab-tagline');
  });
});
