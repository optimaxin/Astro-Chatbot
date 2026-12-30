import { describe, expect, it } from 'vitest';
import { redactDeep, redactSensitive } from '../src/redact';

describe('redactSensitive: masks obvious identifiers', () => {
  const cases: [string, string, string][] = [
    ['email', 'write to asha.rao+med@example.co.in please', 'write to [email] please'],
    ['mobile 10 digits', 'call me on 9876543210 tonight', 'call me on [phone] tonight'],
    ['mobile +91 spaced', 'my number is +91 98765 43210.', 'my number is [phone].'],
    ['mobile +91 hyphen', 'reach +91-9876543210 anytime', 'reach [phone] anytime'],
    ['mobile with 0 prefix', 'dial 09876543210 now', 'dial [phone] now'],
    ['mobile 98765-43210', 'it is 98765-43210', 'it is [phone]'],
    ['mobile 4-3-3 groups', 'it is 9876 543 210', 'it is [phone]'],
    ['international', 'whatsapp +44 7700 900123 for me', 'whatsapp [phone] for me'],
    ['aadhaar plain', 'aadhaar 234567890123 is on the form', 'aadhaar [id-number] is on the form'],
    ['aadhaar spaced', 'my id 2345 6789 0123 ok', 'my id [id-number] ok'],
    ['aadhaar hyphenated', 'id 2345-6789-0123 ok', 'id [id-number] ok'],
    ['PAN', 'PAN is ABCDE1234F for tax', 'PAN is [id-number] for tax'],
    ['PAN lowercase', 'pan abcde1234f', 'pan [id-number]'],
    ['ABHA plain 14 digits', 'ABHA 12345678901234 here', 'ABHA [id-number] here'],
    ['ABHA hyphenated', 'health id 12-3456-7890-1234 here', 'health id [id-number] here'],
    ['long digit run (MRN)', 'MRN was 123456789 at the lab', 'MRN was [id-number] at the lab'],
    ['report id with cue', 'report no: LAB/2024/00123 attached', 'report no: [id-number] attached'],
    ['dob cue + dd/mm/yyyy', 'DOB: 14/03/1987, female', 'DOB: [date-of-birth], female'],
    ['d.o.b cue', 'd.o.b 14-03-1987', 'd.o.b [date-of-birth]'],
    ['born on + words', 'I was born on 14 March 1987 in Pune', 'I was born on [date-of-birth] in Pune'],
    ['born on + month first', 'born on March 14, 1987', 'born on [date-of-birth]'],
    ['born in year', 'born in 1987 so I am older', 'born in [date-of-birth] so I am older'],
    ['date of birth ISO', 'date of birth is 1987-03-14', 'date of birth is [date-of-birth]'],
    ['janam cue', 'janam tithi 14/03/1987', 'janam tithi [date-of-birth]'],
    ['devanagari cue', 'जन्म 14/03/1987 को हुआ', 'जन्म [date-of-birth] को हुआ'],
    ['pin after cue', 'my pincode is 411001 in Pune', 'my pincode is [pin-code] in Pune'],
    ['PIN: cue', 'PIN: 560001', 'PIN: [pin-code]'],
    ['url with query', 'see https://lab.example.com/report?id=abc&token=xyz now', 'see [url] now'],
    ['url with token path', 'open https://x.example.com/r/AbCdEfGhIjKlMnOpQrStUvWx12 today', 'open [url] today'],
  ];
  it.each(cases)('%s', (_name, input, expected) => {
    expect(redactSensitive(input)).toBe(expected);
  });

  it('keeps a plain URL without query or token', () => {
    expect(redactSensitive('read https://www.who.int/health-topics for more.')).toBe('read https://www.who.int/health-topics for more.');
  });
});

describe('redactSensitive: never mangles clinical content', () => {
  const clinical = [
    'My HbA1c is 6.8 and my TSH is 6.2 mIU/L',
    'BP 140/90 and pulse 72 this morning',
    'I take metformin 500 mg twice daily and 1000 mcg of B12',
    'I am 45 years old, weight 72.5 kg, BMI 27.4',
    'fasting sugar 126 mg/dL, post-meal 180, LDL 130, HDL 42',
    'vitamin D 18 ng/mL, creatinine 1.1, eGFR 85',
    'platelets 150000 and WBC 11,200 last week',
    'blood pressure 120/80, glucose readings 98 109 112 over three days',
    'HbA1c 6.8% on 12/03/2025',
    'The report ran 2019 2020 2021 in a row',
    'I walk 10000 steps and sleep 7.5 hours; calories 1800',
    'Take 2 tablets of 650 mg after food for 5 days',
    'my pin is stuck in the knee, 6 weeks of pain',
    'Dated 1.5 mg/kg; ratio 0.9876543210 is a decimal',
  ];
  it.each(clinical)('%s', (text) => {
    expect(redactSensitive(text)).toBe(text);
  });

  it('is idempotent', () => {
    const messy = 'DOB 14/03/1987, +91 98765 43210, a@b.com, ABCDE1234F, 2345 6789 0123, pin 411001, HbA1c 6.8, MRN 123456789';
    const once = redactSensitive(messy);
    expect(once).toBe('DOB [date-of-birth], [phone], [email], [id-number], [id-number], pin [pin-code], HbA1c 6.8, MRN [id-number]');
    expect(redactSensitive(once)).toBe(once);
  });

  it('leaves empty text alone and redacts strings deep inside objects without touching numbers or keys', () => {
    expect(redactSensitive('')).toBe('');
    expect(redactDeep({ a: ['x@y.com', 5, { b: 'call 9876543210' }], n: 3, ok: true, none: null })).toEqual(
      { a: ['[email]', 5, { b: 'call [phone]' }], n: 3, ok: true, none: null });
  });
});
