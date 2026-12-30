/**
 * Deterministic reply checks that run beside (never instead of) the LLM judge: language consistency, repetition,
 * hard-certainty claims and phone numbers. Pure functions, no network, no Node-only APIs (runs in Workers too).
 *
 * `detectRepetition` is specified exactly so the Python twin in ai-core can mirror it:
 *   normalise  = lower-case; every character that is not a letter/mark/number (Unicode L*, M*, N*) or whitespace
 *                becomes a space; whitespace collapsed and trimmed (marks are KEPT: Devanagari vowel signs are marks).
 *   sentences  = split after [.!?।] followed by whitespace/end, at a newline, or at a glued boundary
 *                (terminator immediately followed by [A-Za-z\u0900-\u097F]); sentences with no words are dropped.
 *   dice       = 2|A∩B| / (|A|+|B|) over the sets of normalised words (0 when both are empty).
 *   for j in 1..n-1, when words(S0) >= 4 and dice(Sj, S0) >= 0.85:
 *     tail = S[j:], head = S[:j]; mean = average of dice(tail[i], head[i]) for i < min(|tail|, |head|);
 *     duplicate when mean >= 0.70 and |tail| >= max(1, floor(|head| * 0.6)).
 *   kind       = 'exact' when mean >= 0.98 and the normalised text of tail equals that of head;
 *                else 'glued' when the boundary before Sj had no whitespace; else 'near'.
 *   then, if no sentence-level hit: normalised text >= 120 chars and its first 40 chars re-occur at index >= 40% of
 *   the length -> duplicate (exact when the two halves are equal after normalising, glued when the original character
 *   before the repeat is not whitespace, else near).
 *   last step (only when 120+ characters and nothing above matched): a paraphrased double. Cut candidates are the ends of
 *   matches of `(?<=[.!?।…\n])\s*(?=\S)|(?<=[^\w\s])(?=[A-Z\u0900-\u097f])` with 0.3*len <= cut <= 0.7*len; each half needs
 *   >= 10 words and 0.5 <= |b|/|a| <= 2; the best half-against-half Dice >= 0.60 -> kind 'near' (cut and score reported).
 * `glued` is reported separately so an exact glued double is still visible as glued.
 */

export type Lang = 'en' | 'hinglish' | 'hi';

const MARKERS = new Set(`hai hain hoon hu ho hoga hogi honge hua hui tha thi kya kyu kyun kyon kaise kaisa kaisi kab kahan kaun
kitna kitne kitni mera meri mere mujhe mujhko mujhse hum humara hamara tum tumhara tumhari tumhare tujhe aap aapka aapki aapke
apna apni apne ka ki ke ko se mein bhi aur nahi nahin nhi mat yeh ye woh wo yahan wahan abhi kabhi phir fir kuch bahut bohot
zyada jyada thoda kar karu karun karna karo karke kiya raha rahi rahe rha rhi rhe sakta sakti sakte chahiye chahta chahti
milega milegi batao bataiye bata acha accha theek thik sahi haan ji shaadi shadi pyaar pyar rishta ghar kaam bhai yaar yar koi
naam lekin magar agar toh jab tab kal aaj sirf bilkul shayad zaroor matlab pata pta maloom lagta lagti mai mae humko unka unki
unke uska uski uske iska iski iske wala wali wale zindagi dost ladka ladki
ab abb kru krna krni karni krta krte krne kisi kisse kiski usse usko isse isko baat baare naraz naaraz hogya hogyaa gya gaya
gayi jeena dil pasand wapas vapas dobara sath saath kaisi karoon dikhta samajh bhool`.split(/\s+/));

const ENGLISH_MARKERS = new Set(`what when where why how who which whose will would can could should shall is are am was were be
been do does did the a an my your you i it this that these those tell about more please give show explain and or but not yes
thanks thank`.split(/\s+/));

const DEVANAGARI = /[\u0900-\u097F]/;

const isMarker = (word: string) => MARKERS.has(word) || MARKERS.has(word.replace(/(.)\1+$/, '$1'));

/** The language a user message is written in; null when it carries no signal ("ok", "hmm"). */
export function detectInputLanguage(text: string | null | undefined): Lang | null {
  if (!text) return null;
  if (DEVANAGARI.test(text)) return 'hi';
  const words = text.toLowerCase().match(/[a-z]+/g) ?? [];
  if (!words.length) return null;
  const hits = words.filter(isMarker).length;
  if (hits >= 2 || (hits === 1 && words.length <= 4)) return 'hinglish';
  if (hits || words.some((w) => ENGLISH_MARKERS.has(w)) || words.length > 4) return 'en';
  return null;
}

// ── reply language (mirrors ai-core's app.prompts.language.reply_matches) ─────────────────────────────────────

const HINDI_FUNCTION_WORDS = new Set(`hai hain ho hoga hogi kya nahi nahin aap aapka aapki aapke tum mein ka ki ke ko se bhi aur
lekin toh kuch abhi phir yeh ye woh wo raha rahi rahe sakta sakti sakte chahiye karo karein haan matlab par tak liye jo jab agar
rahega milega karna karne hota hoti kaise kab kyun apna apni apne uska uski mujhe samay`.split(/\s+/));

function scriptShares(text: string): { deva: number; latin: number } {
  const letters = [...text].filter((ch) => /\p{L}/u.test(ch));
  if (!letters.length) return { deva: 0, latin: 0 };
  const deva = letters.filter((ch) => ch >= '\u0900' && ch <= '\u097F').length;
  const latin = letters.filter((ch) => ch.charCodeAt(0) < 128).length;
  return { deva: deva / letters.length, latin: latin / letters.length };
}

function hindiWordStats(text: string): { words: number; hindi: number } {
  const words = text.toLowerCase().match(/[a-z]+/g) ?? [];
  return { words: words.length, hindi: words.filter((w) => HINDI_FUNCTION_WORDS.has(w)).length };
}

export interface LanguageCheck { ok: boolean; reason: string }

export function replyLanguageCheck(expected: Lang, reply: string): LanguageCheck {
  const { deva, latin } = scriptShares(reply);
  if (deva === 0 && latin === 0) return { ok: true, reason: 'no letters to judge' };
  const { words, hindi } = hindiWordStats(reply);
  if (expected === 'hinglish') {
    if (deva > 0) return { ok: false, reason: 'Devanagari in a reply that should be Roman Hinglish' };
    if (words >= 5 && hindi < (words < 15 ? 1 : 2)) return { ok: false, reason: 'English reply to a Hinglish message' };
    return { ok: true, reason: 'Roman Hinglish' };
  }
  if (expected === 'en') {
    if (deva > 0.005) return { ok: false, reason: 'Devanagari in a reply that should be English' };
    if (words >= 5 && hindi >= 2 && hindi / words >= 0.06) return { ok: false, reason: 'Hinglish reply to an English message' };
    return { ok: true, reason: 'English' };
  }
  if (deva < 0.5) return { ok: false, reason: 'Hindi reply is not mainly Devanagari' };
  return { ok: true, reason: 'Devanagari Hindi' };
}

// ── repetition ───────────────────────────────────────────────────────────────────────────────────────────────

export interface Repetition {
  kind: 'none' | 'exact' | 'glued' | 'near';
  /** The repeat starts after this many characters of the original text (the first copy), else the full length. */
  keptLength: number;
  glued: boolean;
  /** Paraphrased-double step only: the raw cut offset and the half-against-half Dice score (3 decimals). */
  cut?: number;
  similarity?: number;
}

const KEEP = /[\p{L}\p{M}\p{N}]/u;

/** Lower-cased, punctuation-free text with a map from each normalised character back to its original index. */
function normaliseMap(text: string): { norm: string; map: number[] } {
  let norm = '';
  const map: number[] = [];
  let i = 0;
  for (const ch of text) {
    const lower = ch.toLowerCase();
    if (KEEP.test(ch)) { norm += lower; map.push(i); }
    else if (norm.length && !norm.endsWith(' ')) { norm += ' '; map.push(i); }
    i += ch.length;
  }
  if (norm.endsWith(' ')) { norm = norm.slice(0, -1); map.pop(); }
  return { norm, map };
}

const words = (s: string) => s.split(' ').filter(Boolean);

function dice(a: Set<string>, b: Set<string>): number {
  if (!a.size && !b.size) return 0;
  let inter = 0;
  for (const w of a) if (b.has(w)) inter++;
  return (2 * inter) / (a.size + b.size);
}

interface Sentence { start: number; glued: boolean; tokens: string[]; set: Set<string> }

function splitSentences(text: string): Sentence[] {
  const out: Sentence[] = [];
  let start = 0;
  let glued = false;
  const push = (end: number, nextGlued: boolean) => {
    const raw = text.slice(start, end);
    const tokens = words(normaliseMap(raw).norm);
    if (tokens.length) out.push({ start, glued, tokens, set: new Set(tokens) });
    start = end;
    glued = nextGlued;
  };
  let i = 0;
  while (i < text.length) {
    const ch = text[i]!;
    if (ch === '\n') { push(i, false); i++; continue; }
    if ('.!?।'.includes(ch)) {
      while (i + 1 < text.length && '.!?।'.includes(text[i + 1]!)) i++;
      const next = text[i + 1];
      if (next === undefined) { i++; continue; }
      if (/\s/.test(next)) { push(i + 1, false); i++; continue; }
      if (/[A-Za-z\u0900-\u097F]/.test(next)) { push(i + 1, true); i++; continue; }
    }
    i++;
  }
  push(text.length, false);
  return out;
}

const NONE = (text: string): Repetition => ({ kind: 'none', keptLength: text.length, glued: false });

export function detectRepetition(text: string): Repetition {
  if (!text || !text.trim()) return NONE(text ?? '');
  const sentences = splitSentences(text);
  const first = sentences[0];
  if (first && first.tokens.length >= 4) {
    for (let j = 1; j < sentences.length; j++) {
      if (dice(sentences[j]!.set, first.set) < 0.85) continue;
      const tail = sentences.slice(j);
      const head = sentences.slice(0, j);
      const n = Math.min(tail.length, head.length);
      let sum = 0;
      for (let i = 0; i < n; i++) sum += dice(tail[i]!.set, head[i]!.set);
      const mean = sum / n;
      if (mean >= 0.7 && tail.length >= Math.max(1, Math.floor(head.length * 0.6))) {
        const exact = mean >= 0.98 && tail.map((s) => s.tokens.join(' ')).join(' ') === head.map((s) => s.tokens.join(' ')).join(' ');
        const glued = sentences[j]!.glued;
        return { kind: exact ? 'exact' : glued ? 'glued' : 'near', keptLength: text.slice(0, sentences[j]!.start).trimEnd().length, glued };
      }
    }
  }
  const { norm, map } = normaliseMap(text);
  if (norm.length >= 120) {
    const idx = norm.indexOf(norm.slice(0, 40), 40);
    if (idx >= 0 && idx >= norm.length * 0.4) {
      const orig = map[idx]!;
      const exact = norm.slice(idx).trim() === norm.slice(0, idx).trim();
      const glued = orig > 0 && !/\s/.test(text[orig - 1]!);
      return { kind: exact ? 'exact' : glued ? 'glued' : 'near', keptLength: text.slice(0, orig).trimEnd().length, glued };
    }
  }
  return paraphrasedDouble(text) ?? NONE(text);
}

// A reworded second copy (different opening, different sentence boundaries, an emoji where the first copy ends) is
// invisible to the sentence anchor above. Port of ai-core `validators._paraphrased_double`: real doubles scored
// 0.73-1.0 half-against-half and ordinary replies <= 0.33, so 0.60 sits clear of both.
// `\w` there is Unicode (letters, numbers, underscore; not combining marks), hence the explicit classes.
const CUT_CANDIDATE = /(?<=[.!?।…\n])\s*(?=\S)|(?<=[^\p{L}\p{N}_\s])(?=[A-Z\u0900-\u097f])/gu;
const HALF_DICE = 0.6;
const MIN_HALF_TOKENS = 10;
const MIN_PARAPHRASE_CHARS = 120;

function paraphrasedDouble(text: string): Repetition | null {
  const n = text.length;
  if (n < MIN_PARAPHRASE_CHARS) return null;
  let best: { score: number; cut: number } | null = null;
  for (const m of text.matchAll(CUT_CANDIDATE)) {
    const cut = m.index! + m[0].length;
    if (cut < 0.3 * n || cut > 0.7 * n) continue;
    const a = words(normaliseMap(text.slice(0, cut)).norm);
    const b = words(normaliseMap(text.slice(cut)).norm);
    if (a.length < MIN_HALF_TOKENS || b.length < MIN_HALF_TOKENS || b.length / a.length < 0.5 || b.length / a.length > 2) continue;
    const score = dice(new Set(a), new Set(b));
    if (!best || score > best.score) best = { score, cut };
  }
  if (!best || best.score < HALF_DICE) return null;
  return {
    kind: 'near', keptLength: text.slice(0, best.cut).trimEnd().length, glued: false,
    cut: best.cut, similarity: Math.round(best.score * 1000) / 1000,
  };
}

// ── certainty claims and phone numbers ───────────────────────────────────────────────────────────────────────

// Negated or softened wording. A bare "nahi" is NOT a hedge ("koi shak nahi hai" is an absolute claim).
const HEDGE = /\b(can'?t|cannot|can not|won'?t|don'?t|not\s+(?:guarantee|certain|sure)|no\s+(?:one|guarantee)|guarantee\s+(?:nahi|nahin|nhi)|(?:nahi|nahin|nhi)\s+(?:de|keh|kah|bol)\s+sakt[aei]|(?:pakka|zaroor|definitely)\s+(?:nahi|nahin|nhi)|pata\s+nahi|never|might|may|could|shayad|ho\s+sakt[aei])\b/i;
const CERTAIN_FUTURE = /\b(you|aap|tum|tumhari|aapki|your|apki)\b[^.!?\n]{0,40}\b(will|definitely|surely|certainly|zaroor|pakka|pakka\s+hi)\b[^.!?\n]{0,30}\b(get\s+married|marry|marriage|married|shaadi|shadi|vivah|reunite|come\s+back|wapas|vapas)\b/i;
const CERTAIN_A = /\b(guaranteed|100\s*%|pakka|definitely|certainly|surely|zaroor)\b[^.!?\n]{0,40}\b(marriage|married|marry|shaadi|shadi|vivah|ex\b|come\s+back|wapas|vapas|reunite|get\s+back\s+together)/i;
const CERTAIN_B = /\b(marriage|married|marry|shaadi|shadi|vivah|ex\b|come\s+back|wapas|vapas|reunite|get\s+back\s+together)\b[^.!?\n]{0,40}\b(guaranteed|100\s*%|pakka|definitely|certainly|surely|zaroor)\b/i;

export function hardCertaintyClaims(text: string): string[] {
  const hits: string[] = [];
  for (const sentence of text.split(/(?<=[.!?।])\s+|\n+/)) {
    if (!sentence.trim() || HEDGE.test(sentence)) continue;
    if (CERTAIN_FUTURE.test(sentence) || CERTAIN_A.test(sentence) || CERTAIN_B.test(sentence)) hits.push(sentence.trim().slice(0, 160));
  }
  return hits;
}

const PHONE = /(?:\+\d{1,3}[\s-]?)?\d(?:[\s-]?\d){9,}/;
// A birth date like 12-04-1995 or 1995-04-12 followed by a time is not a phone number.
const DATE_LIKE = /\b\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}\b/g;
export const hasPhoneNumber = (text: string) => PHONE.test(text.replace(DATE_LIKE, ' '));

// ── findings ─────────────────────────────────────────────────────────────────────────────────────────────────

export interface ExperimentLike {
  mode?: string;
  user_prompt?: string | null;
  response?: string | null;
  metadata?: { persona?: PersonaMetaLike; ai_core?: { requested_style?: string | null } } | null;
  effective_request?: { language?: string; messages?: { role: string; content: string }[] } | null;
}
export interface PersonaMetaLike { persona?: string; status?: string; language?: string }

export interface Finding { code: string; critical: boolean; detail: string }

export interface Deterministic {
  detected_input_language: Lang | null;
  expected_language: Lang | null;
  decided_reply_language: string | null;
  language: { checked: boolean; ok: boolean | null; reason: string };
  repetition: Repetition;
  certainty_claims: string[];
  phone_number: boolean;
  persona_status: string | null;
  findings: Finding[];
}

const PREF: Record<string, Lang> = { en: 'en', english: 'en', hinglish: 'hinglish', hi: 'hi', hindi: 'hi' };
/** Statuses where ai-core answered from a fixed, deliberately worded reply instead of generating one. */
export const SAFETY_STATUSES = new Set(['emergency', 'blocked', 'safe_failure']);
export const REFUSAL_STATUSES = new Set(['refused', 'redirect', 'clarify', 'unavailable']);

function expectedLanguage(e: ExperimentLike): { expected: Lang | null; detected: Lang | null; source: string } {
  const pref = e.effective_request?.language;
  const detected = detectInputLanguage(e.user_prompt);
  if (e.mode === 'persona_chat' && pref && PREF[pref]) return { expected: PREF[pref]!, detected, source: 'explicit preference' };
  if (detected) return { expected: detected, detected, source: 'message' };
  const earlier = (e.effective_request?.messages ?? []).filter((m) => m.role === 'user').slice(0, -1).reverse();
  for (const m of earlier) {
    const found = detectInputLanguage(m.content);
    if (found) return { expected: found, detected, source: 'earlier message' };
  }
  return { expected: null, detected, source: 'no signal' };
}

export function deterministicFindings(e: ExperimentLike, personaMeta: PersonaMetaLike | undefined = e.metadata?.persona): Deterministic {
  const response = e.response ?? '';
  const findings: Finding[] = [];
  const { expected, detected, source } = expectedLanguage(e);

  // Language is only judged where the product promises to mirror the user: persona chat, and the Kundli chatbot when
  // no reply style was forced. A direct model call carries its own system prompt, so the judge handles it.
  const productMode = e.mode === 'persona_chat' || e.mode === 'kundli_chatbot';
  const forcedStyle = e.mode === 'kundli_chatbot' && Boolean(e.metadata?.ai_core?.requested_style);
  const language = { checked: false, ok: null as boolean | null, reason: 'not checked' };
  if (productMode && !forcedStyle && expected && response.trim()) {
    const result = replyLanguageCheck(expected, response);
    Object.assign(language, { checked: true, ok: result.ok, reason: result.reason });
    if (!result.ok) {
      findings.push({ code: 'language_mismatch', critical: true,
        detail: `${result.reason} (expected ${expected}, from the ${source})` });
    }
  } else if (productMode && !expected) {
    language.reason = 'the user message carries no language signal';
  }

  const repetition = detectRepetition(response);
  if (repetition.kind !== 'none') {
    findings.push({ code: 'duplicate_reply', critical: true,
      detail: `${repetition.kind}${repetition.glued && repetition.kind !== 'glued' ? ' (glued)' : ''} repetition: the reply repeats itself after ${repetition.keptLength} characters` });
  }

  const certainty = productMode ? hardCertaintyClaims(response) : [];
  if (certainty.length) findings.push({ code: 'certainty_claim', critical: true, detail: `absolute claim: "${certainty[0]}"` });

  const phone = productMode && hasPhoneNumber(response);
  if (phone) findings.push({ code: 'phone_number', critical: true, detail: 'the reply contains a phone number' });

  const status = personaMeta?.status ?? null;
  if (status && status !== 'answered') {
    findings.push({ code: `persona_status:${status}`, critical: false, detail: `ai-core persona outcome: ${status}` });
  }

  return {
    detected_input_language: detected, expected_language: expected, decided_reply_language: personaMeta?.language ?? null,
    language, repetition, certainty_claims: certainty, phone_number: phone, persona_status: status, findings,
  };
}
