import type { RemedySourceMeta } from '../types';

const STATUS_LABEL: Record<RemedySourceMeta['kb_status'], string> = {
  exact: 'documented',
  partial: 'partly documented',
  conflict: 'sources differ',
  not_found: 'not documented',
};

/** Where the practices in this reply are documented (ai-core `remedy_sources`). Renders nothing when there are none. */
export default function RemedySources({ sources }: { sources?: RemedySourceMeta[] }) {
  if (!sources?.length) return null;
  return (
    <div className="kv-block">
      <h3 className="sub-title">Remedy sources</h3>
      {sources.map(s => (
        <div key={s.remedy_id} className="remedy-source">
          <div className="kv"><span>{s.name}</span><span className="mono">{STATUS_LABEL[s.kb_status] ?? s.kb_status}</span></div>
          {s.documented_in.map(d => (
            <p key={d.chunk_id} className="hint">· {d.title}{d.pages ? `, p. ${d.pages}` : ''}</p>
          ))}
          {s.variants.map(v => (
            <p key={`${v.aspect}-${v.wording}`} className="hint">· {v.aspect}: {v.wording} ({v.where})</p>
          ))}
          <p className="hint">{s.note}</p>
        </div>
      ))}
    </div>
  );
}
