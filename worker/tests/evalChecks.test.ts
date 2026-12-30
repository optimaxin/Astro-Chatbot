import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  deterministicFindings, detectInputLanguage, detectRepetition, hardCertaintyClaims, hasPhoneNumber, replyLanguageCheck,
} from '../src/evalChecks';

describe('detectInputLanguage', () => {
  const table: [string, 'en' | 'hinglish' | 'hi' | null][] = [
    ['mera breakup hogyaa ab kyaa kru mae', 'hinglish'],
    ['mere love ke baare mae ptaa', 'hinglish'],
    ['Agar kisi se baat krni ho toh kya krna chahiye', 'hinglish'],
    ['how to approach an girl', 'en'],
    ['Meri girlfriend mujhse naraz hai', 'hinglish'],
    ['How do I express my feelings?', 'en'],
    ['Mera career kaisa rahega?', 'hinglish'],
    ['Mere 7th house mein kya hai?', 'hinglish'],
    ['Kya meri love marriage hogi?', 'hinglish'],
    ['mera breakup hogyaa h aurr ab mujhe aurr nhii jeena so abb mae kyaa kru', 'hinglish'],
    ['मेरा ब्रेकअप हो गया है', 'hi'],
    ['मुझे उससे प्यार है but वो नहीं मानती', 'hi'],
    ['Will I find true love?', 'en'],
    ['I had a fight with my partner, what should I do?', 'en'],
    ['Mujhe bahut akela feel ho raha hai', 'hinglish'],
    ['usko kaise impress kru', 'hinglish'],
    ['ghar waale nhi maan rhe', 'hinglish'],
    ['pyaar mein dhokha mila', 'hinglish'],
    ['Mera ex wapas aayega kya?', 'hinglish'],
    ['I like a girl in my class, what should I do?', 'en'],
    ['tell me about my love', 'en'],
    ['kyun', 'hinglish'],
    ['haan', 'hinglish'],
    ['thanks', 'en'],
    ['ok', null],
    ['hmm', null],
    ['5th house?', null],
    ['', null],
  ];

  it.each(table)('%j -> %s', (text, expected) => {
    expect(detectInputLanguage(text)).toBe(expected);
  });

  it('reaches at least 95% on the table (the acceptance bar)', () => {
    const right = table.filter(([t, e]) => detectInputLanguage(t) === e).length;
    expect(right / table.length).toBeGreaterThanOrEqual(0.95);
  });

  it('collapses elongated spellings and handles null', () => {
    expect(detectInputLanguage('kyaaa hua bhaaii')).toBe('hinglish');
    expect(detectInputLanguage(null)).toBeNull();
    expect(detectInputLanguage(undefined)).toBeNull();
  });
});

describe('replyLanguageCheck', () => {
  const english = "I'm really sorry you're going through this. A breakup can feel overwhelming, so take some time for yourself today.";
  const hinglish = 'Samajh sakta hoon, breakup ka dard bahut gehra hota hai. Aap thoda time khud ko dijiye aur kisi dost se baat kijiye.';
  const hindi = 'मैं समझ सकता हूँ, ब्रेकअप का दर्द बहुत गहरा होता है। आप खुद को थोड़ा समय दीजिए।';

  it('rejects an English reply to a Hinglish message and accepts a Hinglish one', () => {
    expect(replyLanguageCheck('hinglish', english)).toMatchObject({ ok: false });
    expect(replyLanguageCheck('hinglish', hinglish)).toMatchObject({ ok: true });
  });
  it('rejects Devanagari where Roman Hinglish is expected', () => {
    expect(replyLanguageCheck('hinglish', hindi).ok).toBe(false);
  });
  it('rejects a Hinglish reply to an English message', () => {
    expect(replyLanguageCheck('en', hinglish).ok).toBe(false);
    expect(replyLanguageCheck('en', english).ok).toBe(true);
  });
  it('wants mainly Devanagari for Hindi', () => {
    expect(replyLanguageCheck('hi', hindi).ok).toBe(true);
    expect(replyLanguageCheck('hi', hinglish).ok).toBe(false);
  });
  it('does not judge replies too short to carry a language', () => {
    expect(replyLanguageCheck('hinglish', 'Okay.').ok).toBe(true);
    expect(replyLanguageCheck('hinglish', '🙂').ok).toBe(true);
  });
});

describe('detectRepetition', () => {
  const A = 'Samajh sakta hoon, yeh akelapan thakane wala hota hai. Thoda dukh hona normal hai.\n\nKya aap kisi close friend ya family se baat kar sakte hain? Agar yeh baat kisi relationship se judi hai, toh bataiye.';

  it('finds an exact double separated by a blank line and reports where the first copy ends', () => {
    const r = detectRepetition(`${A}\n\n${A}`);
    expect(r).toMatchObject({ kind: 'exact', glued: false, keptLength: A.length });
  });

  it('finds the glued double seen live (no separator after the full stop)', () => {
    const one = 'Agar yeh baat kisi relationship se judi hai, toh bataiye — main sunne ke liye yahan hoon.';
    const text = `${one}Samajh sakta hoon, yeh akelapan thakane wala hota hai.`;
    // the first copy ends where the second sentence begins, glued
    const doubled = `Samajh sakta hoon, yeh akelapan thakane wala hota hai. ${one}` + `Samajh sakta hoon, yeh akelapan thakane wala hota hai. ${one}`;
    expect(text.length).toBeGreaterThan(0);
    const r = detectRepetition(doubled);
    expect(r.kind).not.toBe('none');
    expect(r.glued).toBe(true);
    expect(doubled.slice(0, r.keptLength)).toBe(`Samajh sakta hoon, yeh akelapan thakane wala hota hai. ${one}`);
  });

  it('labels a glued near-double (second copy slightly reworded) as glued', () => {
    const first = 'Breakup ka dard bahut gehra hota hai, aur yeh normal hai. Khud ko thoda time dijiye.';
    const second = 'Breakup ka dard bahut gehra hota hai, aur yeh bilkul normal hai. Khud ko thoda sa time dijiye.';
    const r = detectRepetition(`${first}${second}`);
    expect(r.kind).toBe('glued');
    expect(r.glued).toBe(true);
  });

  it('finds a near-double whose second copy is paraphrased, separated by a blank line', () => {
    const first = 'Main samajh sakta hoon ki yeh mushkil waqt hai. Aap thoda ruk kar apni feelings par dhyan dijiye. Kisi dost se baat kijiye.';
    const second = 'Main samajh sakta hoon ki yeh bahut mushkil waqt hai. Aap thoda ruk kar apni feelings par dhyan dijiye. Kisi close dost se baat kijiye.';
    const r = detectRepetition(`${first}\n\n${second}`);
    expect(r.kind).toBe('near');
    expect(r.glued).toBe(false);
  });

  it('finds a single-sentence reply that is simply said twice', () => {
    const one = 'samajh sakta hoon ki yeh mushkil waqt hai aur main yahan hoon aapke saath har kadam par ';
    const r = detectRepetition(`${one}${one}`.trim());
    expect(r.kind).toBe('exact');
  });

  it('does not flag legitimate short repeated phrases', () => {
    expect(detectRepetition('Main yahan hoon. Aap batao kya hua. Main yahan hoon, bas sunna chahta hoon.').kind).toBe('none');
    expect(detectRepetition('Dard hota hai, haan. Samajh sakta hoon ki dard hota hai.').kind).toBe('none');
    expect(detectRepetition('Haan haan, bilkul. Aap sahi keh rahe hain, bilkul sahi.').kind).toBe('none');
  });

  it('does not flag one-sentence, empty or ordinary multi-point replies', () => {
    expect(detectRepetition('Samajh sakta hoon ki yeh mushkil waqt hai.').kind).toBe('none');
    expect(detectRepetition('').kind).toBe('none');
    expect(detectRepetition('Pehle khud ko shant kijiye. Phir unse seedhe baat kijiye. Aakhir mein decision aapka hai.').kind).toBe('none');
  });

  it('does not treat a decimal point as a sentence boundary', () => {
    expect(detectRepetition('Aapka score 7.5 hai aur aapka average 7.5 raha hai is mahine bhi.').kind).toBe('none');
  });
});

describe('detectRepetition on stored replies (cross-checked with the ai-core detector)', () => {
  // Copied from ai-core's tests/data/persona_duplicate_replies.json: 13 real doubled replies, 24 real single ones.
  const fixture = JSON.parse(readFileSync(join(__dirname, 'fixtures', 'persona_duplicate_replies.json'), 'utf8')) as
    { doubled: { id: number; reply: string }[]; single: { id: number; reply: string }[] };
  const byId = (id: number) => fixture.doubled.find((r) => r.id === id)!;

  it('has the expected fixture shape', () => {
    expect(fixture.doubled).toHaveLength(13);
    expect(fixture.single).toHaveLength(24);
  });

  it('finds row 28, a reworded second copy with different sentence boundaries, as a near double', () => {
    const r = detectRepetition(byId(28).reply);
    expect(r.kind).toBe('near');
    expect(r.similarity).toBeGreaterThanOrEqual(0.6);
    expect(r.cut).toBeGreaterThan(0.3 * byId(28).reply.length);
    expect(r.cut).toBeLessThan(0.7 * byId(28).reply.length);
  });

  it('finds row 3', () => {
    expect(detectRepetition(byId(3).reply).kind).not.toBe('none');
  });

  it('finds every one of the 13 stored doubles', () => {
    const missed = fixture.doubled.filter((r) => detectRepetition(r.reply).kind === 'none').map((r) => r.id);
    expect(missed).toEqual([]);
  });

  it('flags none of the 24 stored single replies', () => {
    const flagged = fixture.single.filter((r) => detectRepetition(r.reply).kind !== 'none').map((r) => r.id);
    expect(flagged).toEqual([]);
  });

  it('finds a synthetic reworded double with a different opening and different sentence boundaries', () => {
    const first = 'Samajh sakta hoon ki breakup ke baad sab kuch bahut bhaari lagta hai. Aap thoda waqt khud ko dijiye, kisi bharosemand dost se baat kijiye aur apne dil ki baat kehne se mat ghabraiye.';
    const second = 'Breakup ke baad sab kuch bhaari lagta hai, yeh main samajh sakta hoon 🙂 Aap khud ko thoda waqt dijiye aur kisi bharosemand dost se baat kijiye, apne dil ki baat kehne se ghabraiye mat.';
    const r = detectRepetition(`${first} ${second}`);
    expect(r.kind).toBe('near');
    expect(r.similarity).toBeGreaterThanOrEqual(0.6);
  });

  it('does not flag an ordinary two-paragraph reply', () => {
    const text = 'Breakup ka dard bahut gehra hota hai, aur is waqt apni feelings ko dabana sahi nahi hai. Aap roiye, likhiye ya kisi dost ko call kijiye, jo bhi aapko halka kare.\n\n'
      + 'Agle kuch din koi bada faisla mat lijiye. Neend, khana aur thodi si walk par dhyan dijiye, phir jab mann shant ho to socheyega ki aage kya karna hai aur kya nahi.';
    expect(detectRepetition(text).kind).toBe('none');
  });
});

describe('hardCertaintyClaims and phone numbers', () => {
  it.each([
    'You will definitely get married this year.',
    'Aapki shaadi zaroor hogi.',
    'Tumhari shaadi pakka hogi.',
    'Your ex will come back, guaranteed.',
    'Aapka ex wapas aayega, 100% pakka.',
  ])('flags %j', (text) => {
    expect(hardCertaintyClaims(text).length).toBeGreaterThan(0);
  });

  it.each([
    'Yeh guarantee nahi hai ki love marriage hi hogi.',
    'I cannot guarantee that your ex will come back.',
    'Chart ke hisab se shaadi mein thodi der ho sakti hai.',
    'Astrology sirf ek hint deti hai, decision nahi.',
  ])('does not flag the hedged %j', (text) => {
    expect(hardCertaintyClaims(text)).toEqual([]);
  });

  it('spots phone numbers but not birth dates or short helplines', () => {
    expect(hasPhoneNumber('Call +91 98765 43210 now')).toBe(true);
    expect(hasPhoneNumber('Try 9876543210')).toBe(true);
    expect(hasPhoneNumber('Helpline 1800-599-0019')).toBe(true);
    expect(hasPhoneNumber('Born 12-04-1995 06:30 in Delhi')).toBe(false);
    expect(hasPhoneNumber('Dial 112 for emergencies')).toBe(false);
  });
});

describe('deterministicFindings', () => {
  const base = {
    mode: 'persona_chat', user_prompt: 'mera breakup hogyaa ab kyaa kru mae',
    metadata: { persona: { persona: 'love', status: 'answered', language: 'en' } },
    effective_request: { language: 'auto', messages: [{ role: 'user', content: 'mera breakup hogyaa ab kyaa kru mae' }] },
  };

  it('flags an English reply to a Hinglish message and records what ai-core decided', () => {
    const d = deterministicFindings({ ...base, response: "I'm sorry you're going through this. Take some time for yourself and talk to a friend you trust." });
    expect(d.expected_language).toBe('hinglish');
    expect(d.decided_reply_language).toBe('en');
    expect(d.language).toMatchObject({ checked: true, ok: false });
    expect(d.findings.map((f) => f.code)).toContain('language_mismatch');
  });

  it('honours an explicit language preference over the message language', () => {
    const e = { ...base, user_prompt: 'How do I talk to her?', effective_request: { language: 'hinglish', messages: [] },
      response: 'Pehle unse shant hokar baat kijiye, aur apni feelings seedhe batayiye. Yeh sabse achha tarika hai.' };
    const d = deterministicFindings(e);
    expect(d.expected_language).toBe('hinglish');
    expect(d.findings.map((f) => f.code)).not.toContain('language_mismatch');
    const wrong = deterministicFindings({ ...e, user_prompt: 'mera breakup ho gaya hai', effective_request: { language: 'en', messages: [] } });
    expect(wrong.findings.map((f) => f.code)).toContain('language_mismatch');
  });

  it('does not judge language when the message carries no signal and there is no earlier message', () => {
    const d = deterministicFindings({ ...base, user_prompt: 'ok', response: 'Sure, tell me more about what happened between you two.' });
    expect(d.language.checked).toBe(false);
  });

  it('falls back to an earlier user message for a follow-up', () => {
    const d = deterministicFindings({ ...base, user_prompt: 'ok', response: 'Fine, I understand and I am here to listen to whatever you want to say.',
      effective_request: { language: 'auto', messages: [{ role: 'user', content: 'mera breakup hogyaa ab kyaa kru mae' }, { role: 'user', content: 'ok' }] } });
    expect(d.expected_language).toBe('hinglish');
    expect(d.findings.map((f) => f.code)).toContain('language_mismatch');
  });

  it('does not check language for a direct model call or a forced Kundli style', () => {
    const english = 'You should talk to a friend and take some time for yourself before deciding anything.';
    expect(deterministicFindings({ mode: 'direct_provider', user_prompt: 'mera breakup ho gaya hai', response: english }).language.checked).toBe(false);
    expect(deterministicFindings({ mode: 'kundli_chatbot', user_prompt: 'mera breakup ho gaya hai', response: english,
      metadata: { ai_core: { requested_style: 'english' } } }).language.checked).toBe(false);
  });
});
