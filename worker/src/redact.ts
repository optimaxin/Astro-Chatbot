/**
 * Best-effort masking of obvious personal identifiers before Health text is stored.
 *
 * This is NOT a guarantee. It catches well-formed emails, phone numbers, Aadhaar / ABHA / PAN style ids, long digit
 * runs, dates of birth that follow a cue word, URLs carrying tokens or query strings, and PIN codes that follow a cue.
 * It cannot reliably find names, addresses, free-text identifiers or anything written in an unusual way, so testers
 * are also told to use made-up details only (healthConsent.ts).
 *
 * It must never change clinical numbers: lab values (HbA1c 6.8, TSH 6.2), blood pressure (140/90), doses (500 mg),
 * ages and counts all stay readable. Only the stored copy is redacted; the text sent to the model is the original.
 * Redaction is idempotent: placeholders contain no digits, so a second pass changes nothing.
 */

const MONTH = '(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)';
const DIG = '[0-9\\u0966-\\u096F]';
const DATE = [
  `${DIG}{1,2}[/.\\-]${DIG}{1,2}[/.\\-]${DIG}{2,4}`,
  `${DIG}{4}-${DIG}{2}-${DIG}{2}`,
  `${DIG}{1,2}(?:st|nd|rd|th)?[\\s.-]+(?:of\\s+)?${MONTH}\\.?[\\s,.-]*${DIG}{2,4}`,
  `${MONTH}\\.?\\s+${DIG}{1,2}(?:st|nd|rd|th)?,?\\s+${DIG}{2,4}`,
].join('|');
const DOB_CUE = "(?:d\\.?\\s?o\\.?\\s?b\\.?|date\\s+of\\s+birth|birth\\s?date|born(?:\\s+on|\\s+in)?|b'?day|janam(?:\\s?(?:tithi|din|date|tareekh))?|जन्म(?:\\s?(?:तिथि|दिनांक|तारीख़?|दिन))?)";
const DOB = new RegExp(`(?<![\\p{L}\\p{N}])(${DOB_CUE}\\s*(?:is|was|:|-|–|—|=|on)?\\s*)(?:${DATE}|(?<=born\\s+in\\s)(?:19|20)\\d{2})(?![\\p{N}])`, 'giu');

const PIN_CUE = '(?:pin\\s?code|pincode|pin|postal\\s+code|zip(?:\\s?code)?|पिन(?:\\s?कोड)?)';
const PIN = new RegExp(`(?<![\\p{L}\\p{N}])(${PIN_CUE}\\s*(?:is|:|-|#|=)?\\s*)[1-9][0-9]{5}(?![\\p{N}])`, 'giu');

const ID_CUE = '(?:mrn|uhid|patient\\s*(?:id|no\\.?|number)|report\\s*(?:id|no\\.?|number)|reg(?:istration)?\\s*(?:id|no\\.?|number)|ref(?:erence)?\\s*(?:id|no\\.?|number)|case\\s*(?:id|no\\.?|number)|ip\\s*(?:no\\.?|number)|opd\\s*(?:no\\.?|number))';
const ID_AFTER_CUE = new RegExp(`(?<![\\p{L}\\p{N}])(${ID_CUE}\\s*[:#=-]?\\s*)(?=[A-Za-z0-9/-]*[0-9]{4})[A-Za-z0-9/-]{5,}`, 'giu');

const EMAIL = /[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}/g;
const URL_RE = /\bhttps?:\/\/[^\s<>"')\]]+/gi;
const PAN = /(?<![A-Za-z0-9])[A-Z]{5}[0-9]{4}[A-Z](?![A-Za-z0-9])/gi;
// ABHA / health id: 14 digits, plain or as 2-4-4-4 groups. Aadhaar: 12 digits, plain or as 4-4-4 groups.
const ABHA = /(?<![0-9])[0-9]{2}[- ]?[0-9]{4}[- ]?[0-9]{4}[- ]?[0-9]{4}(?![0-9])/g;
const AADHAAR = /(?<![0-9])[0-9]{4}[- ]?[0-9]{4}[- ]?[0-9]{4}(?![0-9])/g;
// Phones: Indian mobiles (with or without +91 / 0), a few spaced groupings, and other +country-code numbers.
const PHONES = [
  /(?<![0-9.])(?:(?:\+|00)\s?91[\s-]*|91[\s-]+|0)?[6-9][0-9]{4}[\s-]?[0-9]{5}(?![0-9])/g,
  /(?<![0-9.])(?:(?:\+|00)\s?91[\s-]*)?[6-9][0-9]{3}[\s-][0-9]{3}[\s-][0-9]{3}(?![0-9])/g,
  /(?<![0-9.])(?:(?:\+|00)\s?91[\s-]*)?[6-9][0-9]{2}[\s-][0-9]{3}[\s-][0-9]{4}(?![0-9])/g,
  /(?<![0-9.])\+[1-9][0-9]{0,2}[\s-]?\(?[0-9]{2,5}\)?[\s-]?[0-9]{3,5}[\s-]?[0-9]{3,5}(?![0-9])/g,
  /(?<![0-9.])\(0[0-9]{2,4}\)[\s-]?[0-9]{6,8}(?![0-9])/g,
];
const LONG_DIGITS = /(?<![0-9.,])[0-9]{9,}(?![0-9]|\.[0-9])/g;

const looksLikeYear = (g: string) => /^(?:19|20)[0-9]{2}$/.test(g);

/** Masks obvious identifiers in `text`. Best effort; see the module comment. */
export function redactSensitive(text: string): string {
  if (!text) return text;
  let out = text;
  out = out.replace(URL_RE, (m) => {
    const url = m.replace(/[.,;:!?]+$/, '');
    const tail = m.slice(url.length);
    return /[?#=@]/.test(url) || /[A-Za-z0-9_-]{24,}/.test(url) ? `[url]${tail}` : m;
  });
  out = out.replace(EMAIL, '[email]');
  out = out.replace(DOB, '$1[date-of-birth]');
  out = out.replace(PAN, '[id-number]');
  out = out.replace(ID_AFTER_CUE, '$1[id-number]');
  out = out.replace(ABHA, '[id-number]');
  out = out.replace(AADHAAR, (m) => {
    const groups = m.split(/[- ]/);
    return groups.length === 3 && groups.every(looksLikeYear) ? m : '[id-number]';
  });
  for (const phone of PHONES) out = out.replace(phone, '[phone]');
  out = out.replace(LONG_DIGITS, '[id-number]');
  out = out.replace(PIN, '$1[pin-code]');
  return out;
}

/** Redacts every string inside a JSON-like value (numbers, booleans and keys are left alone). */
export function redactDeep<T>(value: T): T {
  if (typeof value === 'string') return redactSensitive(value) as unknown as T;
  if (Array.isArray(value)) return value.map(redactDeep) as unknown as T;
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([k, v]) => [k, redactDeep(v)])) as T;
  }
  return value;
}
