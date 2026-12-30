// Server-rendered markup checks (no DOM in this test setup): remedy sources show status, pages and variants, and nothing
// renders when the reply offered no remedy.
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { RemedySourceMeta } from '../types';
import RemedySources from './RemedySources';

const documented: RemedySourceMeta = {
  remedy_id: 'kaale_til_daan', name: 'Donating black sesame (kaale til) on Saturday', kb_status: 'exact',
  source_label: 'Lal Kitab material',
  documented_in: [{ title: 'Fasting & Pooja Remedies', file: 'Fasting & Pooja Remedies.pdf', pages: '5-6', chunk_id: 'c1' },
    { title: 'Lal Kitab Remedies', file: 'x.pdf', pages: null, chunk_id: 'c2' }],
  variants: [], note: 'Shows where this practice is described. It does not show that the practice works.',
};
const conflict: RemedySourceMeta = {
  remedy_id: 'shani_puja_saturday', name: 'Shani Dev puja on Saturday', kb_status: 'conflict', source_label: 'fasting and pooja guide',
  documented_in: [], variants: [{ aspect: 'mantra', wording: 'ॐ शनैश्चराय नमः', where: 'fasting and pooja guide pp.5-6' }],
  note: 'Shows where this practice is described.',
};
const missing: RemedySourceMeta = {
  remedy_id: 'radha_krishna_worship', name: 'Radha-Krishna worship', kb_status: 'not_found', source_label: null,
  documented_in: [], variants: [], note: 'This practice is not documented in Tradeva’s reference material.',
};

describe('RemedySources', () => {
  it('renders nothing without sources', () => {
    expect(renderToStaticMarkup(<RemedySources sources={[]} />)).toBe('');
    expect(renderToStaticMarkup(<RemedySources />)).toBe('');
  });

  it('shows status, pages only where known, variants and the note', () => {
    const html = renderToStaticMarkup(<RemedySources sources={[documented, conflict, missing]} />);
    expect(html).toContain('Remedy sources');
    expect(html).toContain('documented');
    expect(html).toContain('Fasting &amp; Pooja Remedies, p. 5-6');
    expect(html).toContain('· Lal Kitab Remedies</p>');                         // no page invented
    expect(html).toContain('sources differ');
    expect(html).toContain('mantra: ॐ शनैश्चराय नमः');
    expect(html).toContain('not documented');
    expect(html).toContain('does not show that the practice works');
    expect(html).not.toContain('c1');                                         // chunk ids are not shown to testers
  });
});
