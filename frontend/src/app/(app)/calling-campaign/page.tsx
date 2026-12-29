'use client';
import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { api, errorMessage } from '@/lib/api';
import { orgPath } from '@/lib/agents';
import { useSession } from '@/lib/session';
import { PageHeader } from '@/components/PageHeader';
import { Spinner, SkeletonRows } from '@/components/Spinner';
import { CampaignRecording } from '@/components/CampaignRecording';

type Lead = { row: number; name: string; phone: string; course?: string; note?: string; vars?: Record<string, string>; state: string; status: string; eligible: boolean; detail: string };
type Call = { current_upload: boolean; request_accepted: boolean; started_at: string; batch_id: number; id: number; name: string; phone: string; state: string; status?: string; dry_run: boolean; filename: string; summary?: string; transcript?: string; duration?: number };
type Queue = { id: string; filename: string; total: number; ready: number; counts: Record<string, number>; next: Lead | null; leads: Lead[] };
type Campaign = { mode: string; stopped: boolean; queue: null | Queue; agents: { id: string; name: string }[]; batch: null | { active: boolean; dialled: number; requested: number; note?: string; agent_name?: string; parallel_calls?: number }; calls: Call[] };
type UploadResult = { accepted: number; rejected: number; rejected_rows: { row: number; reason: string }[]; columns?: { course: boolean; note: boolean; extra: string[] } };

const LABELS: Record<string, string> = {
  waiting: 'Not called',
  calling: 'Awaiting result',
  completed: 'Call ended',
  failed: 'Failed / no result',
  uncertain: 'Needs reconciliation',
  test: 'Test only',
  unavailable: 'Needs review',
};
const BADGE: Record<string, string> = { waiting: '', calling: 'badge-info', completed: 'badge-ok', failed: 'badge-danger', uncertain: 'badge-warn', test: '', unavailable: 'badge-warn' };
const PAGE = 50;

function callResult(c: Call): string {
  if (c.dry_run) return 'Test only · no real call';
  if (c.state === 'calling') return c.request_accepted ? 'Request accepted · ringing' : 'Sending request';
  if (c.state === 'done') return c.status === 'busy' ? 'Busy · not connected' : c.status === 'connected' ? 'Connected' : c.status === 'no_answer' ? 'No answer' : c.status || 'Ended';
  if (c.state === 'start_failed') return 'Could not start';
  if (c.state === 'stuck') return 'Result missing';
  if (c.state === 'uncertain') return 'Needs reconciliation';
  return c.state;
}
function callBadge(c: Call): string {
  if (c.dry_run) return '';
  if (c.state === 'calling') return 'badge-info';
  if (c.state === 'done') return c.status === 'connected' ? 'badge-ok' : 'badge-warn';
  return 'badge-danger';
}

export default function CallingCampaignPage() {
  const { activeMembership } = useSession();
  const orgId = activeMembership?.organization.id;
  const base = orgId ? orgPath(orgId, '/calling-campaign') : '';
  const [data, setData] = useState<Campaign | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [agent, setAgent] = useState('');
  const [message, setMessage] = useState<{ text: string; tone: 'ok' | 'error' } | null>(null);
  const [uploaded, setUploaded] = useState<UploadResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState('all');
  const [page, setPage] = useState(0);
  const [uploadError, setUploadError] = useState('');
  const [mode, setMode] = useState('');
  const [parallel, setParallel] = useState(1);
  const [batchSize, setBatchSize] = useState('10');
  const [action, setAction] = useState('');
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [loadError, setLoadError] = useState('');
  const [updated, setUpdated] = useState('');
  const [confirmLive, setConfirmLive] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const generation = useRef(0), requestId = useRef(0), latest = useRef<Campaign | null>(null);

  async function load(signal?: AbortSignal) {
    if (!base) return;
    const g = generation.current, id = ++requestId.current;
    setRefreshing(true);
    try {
      const next = await api.get<Campaign>(base, { signal });
      if (g !== generation.current || id !== requestId.current) return;
      latest.current = next; setData(next); setLoadError(''); setUpdated(new Date().toLocaleTimeString());
      setAgent((a) => (next.agents.some((item) => item.id === a) ? a : next.agents[0]?.id || ''));
    } catch (e) {
      if (g === generation.current && id === requestId.current && !signal?.aborted) setLoadError(errorMessage(e));
    } finally {
      if (g === generation.current && id === requestId.current) { setLoading(false); setRefreshing(false); }
    }
  }
  useEffect(() => {
    generation.current++; setData(null); latest.current = null; setLoading(true); setLoadError(''); setMode(''); setParallel(1);
    setBatchSize('10'); setAgent(''); setFile(null); setMessage(null); setUploadError(''); setUpdated(''); setUploaded(null);
    let disposed = false; let timer: ReturnType<typeof setTimeout>; const controller = new AbortController();
    async function poll() { await load(controller.signal); if (!disposed) timer = setTimeout(poll, latest.current?.calls.some((c) => c.state === 'calling') ? 2000 : 5000); }
    poll();
    return () => { disposed = true; generation.current++; controller.abort(); clearTimeout(timer); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base]);

  async function act(label: string, fn: () => Promise<string>) {
    const g = generation.current; setBusy(true); setAction(label); setMessage(null);
    try { const result = await fn(); if (g === generation.current) { setMessage({ text: result, tone: 'ok' }); await load(); } }
    catch (e) { if (g === generation.current) setMessage({ text: errorMessage(e), tone: 'error' }); }
    finally { setBusy(false); setAction(''); setConfirmLive(false); }
  }
  const label = (l: string, text: string) => (action === l ? <><Spinner inline label={l} />{l}</> : text);

  const q = data?.queue;
  const selectedMode = mode || data?.mode || 'test';
  const live = selectedMode === 'live';
  const activeCalls = data?.calls.filter((c) => c.state === 'calling') ?? [];
  const current = activeCalls[0];
  const count = Math.min(Number(batchSize), q?.ready ?? 0);
  const validCount = Number.isInteger(count) && count > 0;
  const locked = !!current || !!data?.batch?.active;
  const leads = (q?.leads ?? []).filter((l) => filter === 'all' || l.state === filter);
  const agentName = data?.agents.find((a) => a.id === agent)?.name ?? '';
  const canStart = !busy && !locked && !file && !!agent && !!q?.ready && validCount;

  function upload() {
    return act('Uploading and checking leads…', async () => {
      setUploadError(''); setUploaded(null);
      let r: UploadResult;
      try { r = await api.upload<UploadResult>(`${base}/upload`, file!); }
      catch (e) { setUploadError(errorMessage(e)); throw e; }
      setUploaded(r); setFile(null); setPage(0); setFilter('all'); if (input.current) input.current.value = '';
      return `File uploaded: ${r.accepted} leads ready, ${r.rejected} rows skipped.`;
    });
  }
  function start() {
    return act('Starting calls…', async () => {
      const r = await api.post<{ dialled_now: number; dry_run: boolean }>(`${base}/start`, { agent_id: agent, upload_id: q!.id, count, parallel_calls: Math.min(parallel, count), mode: selectedMode });
      if (!r.dialled_now) return 'No call was placed. Check the lead statuses below.';
      return r.dry_run ? `Test finished for ${r.dialled_now} leads. No real calls were made, and the leads are still ready for live calls.` : `${r.dialled_now} calls requested with ${agentName}. Results appear below as they arrive.`;
    });
  }

  if (!orgId) return null;
  if (!data) {
    return (
      <div className="campaign-ui">
        <PageHeader title="Calling campaigns" description="Upload a list of students, pick an agent and let the AI call them." />
        {loading ? <><Spinner label="Loading queue, agents and call history…" /><SkeletonRows rows={4} /></> : (
          <div className="alert alert-error" role="alert">
            <span>{loadError || 'Campaign status could not be loaded.'}</span>
            <button className="btn btn-secondary btn-sm" disabled={refreshing} onClick={() => load()}>{refreshing ? <Spinner inline label="Retrying…" /> : 'Try again'}</button>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="campaign-ui cc">
      <PageHeader
        title="Calling campaigns"
        description="Upload a list of students, pick an agent and let the AI call them."
        actions={
          <div className="cc-sync" role="status">
            <span className="muted small">{refreshing ? 'Updating…' : updated ? `Updated ${updated}` : ''}</span>
            <button className="btn btn-secondary btn-sm" disabled={refreshing || busy} onClick={() => load()}>Refresh</button>
          </div>
        }
      />

      {loadError && <div className="alert alert-warn" role="alert">{loadError} Showing the last data received; retrying automatically.</div>}

      {/* live status */}
      <section className={`cc-hero ${current ? 'cc-hero-active' : ''} ${live ? 'cc-hero-live' : ''}`} aria-live="polite">
        <div className="cc-hero-main">
          <span className={`cc-mode ${live ? 'cc-mode-live' : ''}`}>{current ? (current.dry_run ? 'Test run' : 'Live calls') : live ? 'Live mode · real phone calls' : 'Test mode · no real calls'}</span>
          <h2>{current ? (current.dry_run ? 'Test simulation running' : `${activeCalls.length} call${activeCalls.length > 1 ? 's' : ''} in progress`) : data.batch?.active ? 'Queue running' : 'No call in progress'}</h2>
          {current ? (
            <ul className="cc-active">
              {activeCalls.map((c) => <li key={c.id}><span className="cc-pulse" aria-hidden="true" /><strong>{c.name}</strong><span className="muted mono">{c.phone}</span></li>)}
            </ul>
          ) : (
            <p className="muted">{q?.next ? <>Next in line: <strong>{q.next.name}</strong> · <span className="mono">{q.next.phone}</span></> : q ? 'No leads are ready to call.' : 'Upload a file to begin.'}</p>
          )}
          {data.stopped && !current && <p className="muted small">The queue is stopped. Starting again continues with the file below.</p>}
        </div>
        {locked && (
          <button className="btn btn-danger" disabled={busy} onClick={() => act('Stopping…', async () => { await api.post(`${base}/stop`); return 'Queue stopped. Calls already ringing will finish.'; })}>
            {label('Stopping…', 'Stop calling')}
          </button>
        )}
      </section>

      {message && <div className={`alert ${message.tone === 'ok' ? 'alert-success' : 'alert-error'}`} role="status">{message.text}</div>}

      {/* step 1 */}
      <section className="panel cc-step">
        <header className="cc-step-head">
          <span className="cc-num">1</span>
          <div>
            <h2>Upload your student list</h2>
            <p className="muted">Excel (.xlsx) or CSV. Needs a name column and a phone column. Course and note are optional. Any other column (like <span className="mono">batch_date</span>) is sent to the agent under the same name.</p>
          </div>
        </header>

        {q && (
          <div className="cc-file">
            <div className="cc-file-icon" aria-hidden="true">XLS</div>
            <div className="cc-file-main">
              <strong>{q.filename}</strong>
              <span className="muted small">{q.total} leads · {q.ready} ready to call</span>
            </div>
            <button className="btn btn-secondary btn-sm" disabled={busy || locked} onClick={() => act('Removing file…', async () => { await api.delete(`${base}/upload`); setFile(null); setUploaded(null); if (input.current) input.current.value = ''; return 'File removed. Call history is kept.'; })}>
              {label('Removing file…', 'Remove')}
            </button>
          </div>
        )}

        <div className="cc-upload">
          <label className={`cc-drop ${file ? 'cc-drop-ready' : ''} ${busy || locked ? 'cc-drop-disabled' : ''}`}>
            <input ref={input} type="file" accept=".xlsx,.csv" disabled={busy || locked} onChange={(e) => { setFile(e.target.files?.[0] ?? null); setUploadError(''); }} />
            <span className="cc-drop-title">{file ? file.name : q ? 'Choose a new file to replace this one' : 'Choose Excel or CSV file'}</span>
            <span className="muted small">{file ? 'Selected. Click Upload to check it.' : 'Click to browse · max 5 MB, 5000 rows'}</span>
          </label>
          <div className="cc-upload-actions">
            <button className="btn btn-primary" disabled={!file || busy || locked} onClick={upload}>{label('Uploading and checking leads…', q ? 'Upload & replace' : 'Upload')}</button>
            <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => act('Downloading template…', async () => { await api.download(`${base}/sample.xlsx`, 'didm-leads-sample.xlsx'); return 'Template downloaded.'; })}>
              {label('Downloading template…', 'Download template')}
            </button>
          </div>
        </div>

        {file && <div className="alert alert-warn"><strong>{file.name}</strong> is selected but not uploaded yet. Click Upload first.</div>}
        {uploadError && <div className="alert alert-error" role="alert"><span><strong>Upload failed:</strong> {uploadError} {q ? 'The previous file is still active.' : ''}</span></div>}
        {locked && <p className="muted small">Stop the queue and wait for active calls to finish before changing the file.</p>}

        {uploaded && (
          <div className="cc-check">
            <p><strong>What will be sent to the agent:</strong></p>
            <div className="cc-chips">
              <span className="cc-chip cc-chip-on">lead_name</span>
              <span className={`cc-chip ${uploaded.columns?.course ? 'cc-chip-on' : ''}`}>course_name{uploaded.columns?.course ? '' : ' · empty'}</span>
              <span className={`cc-chip ${uploaded.columns?.note ? 'cc-chip-on' : ''}`}>detail_note{uploaded.columns?.note ? '' : ' · empty'}</span>
              {uploaded.columns?.extra.map((x) => <span key={x} className="cc-chip cc-chip-on">{x}</span>)}
            </div>
            {!uploaded.columns?.note && <p className="muted small">No note column was found, so the agent gets no extra instructions. Add a <span className="mono">note</span> column for batch date, time, venue or documents.</p>}
            {uploaded.rejected > 0 && (
              <details>
                <summary>{uploaded.rejected} rows skipped. See why</summary>
                <ul className="cc-rejected">{uploaded.rejected_rows.map((r) => <li key={r.row}>Row {r.row}: {r.reason}</li>)}</ul>
              </details>
            )}
          </div>
        )}
      </section>

      {q && <>
        {/* step 2 */}
        <section className="panel cc-step">
          <header className="cc-step-head">
            <span className="cc-num">2</span>
            <div>
              <h2>Start calling</h2>
              <p className="muted">Run a test first. It makes no real calls. When it looks right, switch to live.</p>
            </div>
          </header>

          <div className="cc-mode-switch" role="radiogroup" aria-label="Call mode">
            <button type="button" role="radio" aria-checked={!live} className={`cc-mode-opt ${!live ? 'is-on' : ''}`} disabled={busy || locked} onClick={() => { setMode('test'); setConfirmLive(false); }}>
              <strong>Test</strong><span>No real phone calls</span>
            </button>
            <button type="button" role="radio" aria-checked={live} className={`cc-mode-opt ${live ? 'is-on is-live' : ''}`} disabled={busy || locked} onClick={() => setMode('live')}>
              <strong>Live</strong><span>Actually call students</span>
            </button>
          </div>

          <div className="cc-fields">
            <label className="field"><span className="field-label">Calling agent</span>
              <select className="input" value={agent} onChange={(e) => setAgent(e.target.value)} disabled={busy || locked}>
                <option value="">Choose agent</option>
                {data.agents.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </select>
            </label>
            <label className="field"><span className="field-label">How many leads</span>
              <input className="input" type="number" min={1} max={q.ready || 1} value={batchSize} disabled={busy || locked} onChange={(e) => setBatchSize(e.target.value)} />
            </label>
            <label className="field"><span className="field-label">Calls at the same time</span>
              <select className="input" value={parallel} disabled={busy || locked} onChange={(e) => setParallel(Number(e.target.value))}>
                {[1, 2, 3, 5, 10].map((n) => <option key={n} value={n}>{n === 1 ? '1 · one at a time' : `${n} together`}</option>)}
              </select>
            </label>
          </div>
          {!data.agents.length && <div className="alert alert-warn">No published phone agent is available. Publish an agent with the phone channel first.</div>}

          <div className="cc-start">
            <p className="muted small">{validCount ? <>{live ? 'Will call' : 'Will simulate'} <strong>{count}</strong> of {q.ready} ready leads{agentName ? <> with <strong>{agentName}</strong></> : ''}, {Math.min(parallel, count)} at a time.</> : 'No leads are ready to call.'}</p>
            {live && confirmLive ? (
              <div className="cc-confirm">
                <span>This will place <strong>{count} real phone calls</strong>. Continue?</span>
                <button className="btn btn-primary" disabled={!canStart} onClick={start}>{label('Starting calls…', `Yes, call ${count}`)}</button>
                <button className="btn btn-secondary" disabled={busy} onClick={() => setConfirmLive(false)}>Cancel</button>
              </div>
            ) : (
              <button className="btn btn-primary cc-go" disabled={!canStart} onClick={() => (live ? setConfirmLive(true) : start())}>
                {label('Starting calls…', live ? `Call ${validCount ? count : 0} leads` : `Run test for ${validCount ? count : 0} leads`)}
              </button>
            )}
          </div>
          {!q.ready && <div className="alert alert-warn">Nothing is ready to call. Check the statuses below, or upload a new list.</div>}
          {data.batch && (
            <p className="muted small cc-last">Last batch: {data.batch.agent_name} · {data.batch.dialled} of {data.batch.requested} requested · {data.batch.parallel_calls || 1} at a time · {data.batch.active ? 'running' : data.batch.note === 'no more leads to call' ? 'finished, no more leads' : data.batch.note || 'finished'}</p>
          )}
        </section>

        {/* step 3 */}
        <section className="panel cc-step">
          <header className="cc-step-head">
            <span className="cc-num">3</span>
            <div><h2>Leads in this file</h2><p className="muted">Click a box to filter.</p></div>
            <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => act('Preparing summary…', async () => { await api.download(`${base}/summary.xlsx`, `calling-campaign-summary-${new Date().toISOString().slice(0, 10)}.xlsx`); return 'Summary Excel downloaded.'; })}>{label('Preparing summary…', 'Download summary (Excel)')}</button>
          </header>
          <div className="cc-stats">
            <button className={`cc-stat ${filter === 'all' ? 'is-on' : ''}`} onClick={() => { setFilter('all'); setPage(0); }}><strong>{q.total}</strong><span>All leads</span></button>
            {Object.entries(LABELS).filter(([k]) => k !== 'uncertain' || (q.counts[k] ?? 0) > 0).map(([key, text]) => (
              <button key={key} className={`cc-stat cc-stat-${key} ${filter === key ? 'is-on' : ''}`} onClick={() => { setFilter(key); setPage(0); }}>
                <strong>{q.counts[key] ?? 0}</strong><span>{text}</span>
              </button>
            ))}
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Student</th><th>Phone</th><th>Course</th><th>Note for agent</th><th>Status</th><th>Details</th></tr></thead>
              <tbody>
                {leads.slice(page * PAGE, page * PAGE + PAGE).map((l) => (
                  <tr key={l.row}>
                    <td data-label="Student"><strong>{l.name}</strong></td>
                    <td data-label="Phone" className="mono cc-nowrap">{l.phone}</td>
                    <td data-label="Course">{l.course || <span className="muted">—</span>}</td>
                    <td data-label="Note" className="cc-note">{l.note || <span className="muted">—</span>}{l.vars && Object.keys(l.vars).length > 0 && <span className="muted small cc-vars">{Object.entries(l.vars).map(([k, v]) => `${k}: ${v}`).join(' · ')}</span>}</td>
                    <td data-label="Status"><span className={`badge ${BADGE[l.state] ?? ''}`}>{l.status}</span></td>
                    <td data-label="Details" className="small">{l.detail || <span className="muted">—</span>}</td>
                  </tr>
                ))}
                {!leads.length && <tr><td colSpan={6} className="muted">No leads with this status.</td></tr>}
              </tbody>
            </table>
          </div>
          {leads.length > PAGE && (
            <div className="pagination">
              <p className="muted small">Page {page + 1} of {Math.ceil(leads.length / PAGE)}</p>
              <div className="row">
                <button className="btn btn-secondary btn-sm" disabled={!page} onClick={() => setPage((p) => p - 1)}>Previous</button>
                <button className="btn btn-secondary btn-sm" disabled={(page + 1) * PAGE >= leads.length} onClick={() => setPage((p) => p + 1)}>Next</button>
              </div>
            </div>
          )}
        </section>
      </>}

      {/* history */}
      <section className="panel cc-step">
        <header className="cc-step-head">
          <span className="cc-num cc-num-plain" aria-hidden="true">≡</span>
          <div>
            <h2>Call history</h2>
            <p className="muted">Latest {data.calls.length} calls with summary, transcript and recording. Calls started in Sarvam directly are in <Link href="/outbound-calls/">Outbound calls</Link>.</p>
          </div>
          {data.calls.length > 0 && <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => act('Preparing summary…', async () => { await api.download(`${base}/summary.xlsx`, `calling-campaign-summary-${new Date().toISOString().slice(0, 10)}.xlsx`); return 'Summary Excel downloaded.'; })}>Download Excel</button>}
        </header>
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Student</th><th>Result</th><th>Summary</th><th>Transcript</th><th>Recording</th></tr></thead>
            <tbody>
              {data.calls.map((c) => (
                <tr key={c.id}>
                  <td data-label="Student"><strong>{c.name}</strong><div className="muted small mono">{c.phone}</div><div className="muted small">{new Date(c.started_at).toLocaleString()} · Batch #{c.batch_id}{c.current_upload ? '' : ' · earlier file'}</div></td>
                  <td data-label="Result"><span className={`badge ${callBadge(c)}`}>{callResult(c)}</span>{c.duration ? <div className="muted small">{Math.round(c.duration)} s</div> : null}</td>
                  <td data-label="Summary" className="cc-note small">{c.summary || <span className="muted">—</span>}</td>
                  <td data-label="Transcript">{c.transcript ? <details><summary className="link-button">Read</summary><pre className="transcript">{c.transcript}</pre></details> : c.dry_run ? <span className="muted small">None for tests</span> : c.state === 'calling' ? <Spinner inline label="Waiting…" /> : c.status === 'connected' ? <span className="muted small">Coming from Sarvam…</span> : <span className="muted small">—</span>}</td>
                  <td data-label="Recording"><CampaignRecording key={`${base}:${c.id}`} base={base} call={c} /></td>
                </tr>
              ))}
              {!data.calls.length && <tr><td colSpan={5} className="muted">No calls yet.</td></tr>}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
