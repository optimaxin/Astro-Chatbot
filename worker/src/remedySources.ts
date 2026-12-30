import { z } from 'zod';

/** One `remedy_sources` entry from ai-core (POST /chat and /api/v1/personas/chat): attribution only, never proof a practice works. */
export const remedySourceSchema = z.object({
  remedy_id: z.string().max(64),
  name: z.string().max(200),
  kb_status: z.enum(['exact', 'partial', 'conflict', 'not_found']),
  source_label: z.string().max(400).nullable().optional(),
  documented_in: z.array(z.object({
    title: z.string().max(200), file: z.string().max(200), pages: z.string().max(40).nullable().optional(), chunk_id: z.string().max(200),
  })).max(10).default([]),
  variants: z.array(z.object({ aspect: z.string().max(40), wording: z.string().max(300), where: z.string().max(200) })).max(10).default([]),
  note: z.string().max(400),
});
export type RemedySource = z.infer<typeof remedySourceSchema>;

/** The valid entries of an ai-core `remedy_sources` value (at most 10); anything malformed is dropped, never guessed. */
export function parseRemedySources(value: unknown): RemedySource[] {
  if (!Array.isArray(value)) return [];
  return value.slice(0, 10).flatMap(r => { const ok = remedySourceSchema.safeParse(r); return ok.success ? [ok.data] : []; });
}
