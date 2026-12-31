'use client';

import { useState } from 'react';
import { api, errorMessage, seg } from '@/lib/api';
import { orgPath } from '@/lib/agents';
import type { AgentDetail } from '@/lib/types';
import { Button } from '../Button';
import { ConfirmDialog } from '../ConfirmDialog';
import { FormError, FormSuccess, TextAreaField, TextField } from '../Field';
import { Spinner } from '../Spinner';
import { SarvamConnect } from './SarvamConnect';

interface ScriptState { name: string; instructions: string; sha?: string | null }
interface Backup { at: string; by: string; intro: string | null; states: ScriptState[]; global_prompt: string | null }
interface Script {
  intro: string | null;
  intro_spoken: Record<string, string>;
  states: ScriptState[];
  global_prompt: string | null;
  global_sha?: string | null;
  published_app_version: number | null;
  backups: Backup[];
  diagnostic?: string | null;
  changed?: boolean;
  warning?: string | null;
}

/** Edit the Sarvam agent's opening line and instructions, then commit + publish, all from DIDM. */
export function SarvamScript({ orgId, agent, onChanged }: { orgId: string; agent: AgentDetail; onChanged: (message?: string) => void }) {
  const base = orgPath(orgId, `/agents/${seg(agent.id)}/sarvam-script`);
  const [script, setScript] = useState<Script | null>(null);
  const [intro, setIntro] = useState('');
  const [warning, setWarning] = useState<string | null>(null);
  const [states, setStates] = useState<ScriptState[]>([]);
  const [globalPrompt, setGlobalPrompt] = useState<string | null>(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState<'load' | 'save' | 'commit' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmCommit, setConfirmCommit] = useState(false);
  const [dirty, setDirty] = useState(false);

  function fill(s: Script, from?: Backup) {
    const src = from ?? s;
    setIntro(src.intro ?? '');
    // An old script is saved over the current one, so it carries the current fingerprints.
    setStates((src.states ?? []).filter((x) => !from || s.states.some((y) => y.name === x.name))
      .map((x) => ({ ...x, sha: s.states.find((y) => y.name === x.name)?.sha })));
    setGlobalPrompt(src.global_prompt);
    setDirty(Boolean(from));
  }

  async function load() {
    setBusy('load'); setError(null); setNotice(null); setWarning(null);
    try {
      const s = await api.get<Script>(base);
      setScript(s); fill(s);
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(null); }
  }

  async function save() {
    if (!script) return;
    setBusy('save'); setError(null); setNotice(null); setWarning(null);
    try {
      const body: Record<string, unknown> = { states };
      if (script.intro !== null) body.intro = intro;
      if (script.global_prompt !== null && globalPrompt !== null) { body.global_prompt = globalPrompt; body.global_sha = script.global_sha; }
      const s = await api.put<Script>(base, body);
      setScript(s); fill(s);
      setWarning(s.warning ?? null);
      if (!s.warning) setNotice(s.changed
        ? 'Saved in the Sarvam draft. Calls still use the old version until you press "Commit & publish".'
        : 'Nothing changed.');
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(null); }
  }

  async function commit() {
    setBusy('commit'); setError(null);
    try {
      const out = await api.post<{ app_version: number; variables_added: string[] }>(`${base}/commit`, { message });
      setConfirmCommit(false); setMessage('');
      setNotice(`Sarvam version ${out.app_version} committed and published. The next call uses the new script.${out.variables_added.length ? ` Call variables added from Sarvam: ${out.variables_added.join(', ')}.` : ''}`);
      onChanged(`Sarvam script published as version ${out.app_version}.`);
      const s = await api.get<Script>(base);
      setScript(s); fill(s);
    } catch (e) { setError(errorMessage(e)); setConfirmCommit(false); } finally { setBusy(null); }
  }

  const readable = Boolean(script && (script.states.length || script.global_prompt !== null));
  const notConnected = Boolean(error && /not connected|Connect Sarvam|login expired|Reconnect/i.test(error));

  return (
    <section className="panel sarvam-script" aria-labelledby="sarvam-script-title">
      <div className="section-head">
        <div>
          <h2 id="sarvam-script-title" className="panel-title">Sarvam script</h2>
          <p className="muted">Change what <strong>{agent.name}</strong> says first and how it behaves, then commit. This edits the agent at Sarvam, for every call (not one trainee).</p>
        </div>
        <div className="row">
          <Button variant={script ? 'secondary' : 'primary'} busy={busy === 'load'} disabled={busy !== null} onClick={() => void load()}>
            {script ? 'Reload from Sarvam' : 'Load script from Sarvam'}
          </Button>
        </div>
      </div>
      <FormError message={error} />
      <FormSuccess message={notice} />
      {warning && <div className="alert alert-warn" role="alert">{warning}</div>}
      {notConnected && <>
        <p className="field-hint">Sarvam login lasts 24 hours, then connect again.</p>
        <SarvamConnect orgId={orgId} onConnected={() => void load()} />
      </>}
      {busy === 'load' && !script && <Spinner label="Reading the agent from Sarvam" />}

      {script && !readable && <div className="alert alert-warn"><div>
        <strong>DIDM could not find the script in Sarvam&apos;s answer, so editing and committing are off.</strong>
        <p>Copy the technical details below and send them to your developer. They contain field names and Sarvam&apos;s own tool guide, not your script.</p>
        {script.diagnostic && <>
          <Button size="sm" variant="secondary" onClick={() => { navigator.clipboard.writeText(script.diagnostic ?? '').then(() => setNotice('Technical details copied.'), () => setError('Copy failed. Select the text below and copy it.')); }}>Copy technical details</Button>
          <details><summary>Show details</summary><pre className="transcript">{script.diagnostic}</pre></details>
        </>}
      </div></div>}
      {script && readable && <>
        <p className="sarvam-script-versions">
          <span className="badge">Calls use Sarvam version {script.published_app_version ?? 'not set'}</span>
          <span className="muted small">Below is the Sarvam draft: it reaches calls only after Commit &amp; publish.</span>
        </p>

        <h3>1. Opening line</h3>
        <p className="field-hint">The first thing said on every call. The instructions below cannot change it. When you save it, Sarvam makes the version for each language from this text.</p>
        {script.intro !== null ? (
          <TextAreaField label="Opening line" rows={3} maxLength={2000} value={intro}
            onChange={(e) => { setIntro(e.target.value); setDirty(true); }} />
        ) : <p className="muted">This agent has no opening line set at Sarvam.</p>}
        {Object.keys(script.intro_spoken).length > 0 && <details>
          <summary>What Sarvam says in each language (saved version)</summary>
          <dl className="dl">{Object.entries(script.intro_spoken).map(([lang, text]) => <div key={lang}><dt>{lang}</dt><dd>{text}</dd></div>)}</dl>
        </details>}

        <h3>2. Instructions</h3>
        <p className="field-hint">The agent&apos;s main rules. Most agents only use the <code>start</code> state. Put the most important rule first, use <code>##</code> for section headings, and write call values as <code>{'{{lead_name}}'}</code>.</p>
        {globalPrompt !== null && (
          <TextAreaField label="Global prompt" rows={10} maxLength={60000} value={globalPrompt}
            onChange={(e) => { setGlobalPrompt(e.target.value); setDirty(true); }} />
        )}
        {states.length === 0 && globalPrompt === null && <p className="muted">No instructions were found in this agent&apos;s config.</p>}
        {states.map((st, i) => (
          <TextAreaField key={st.name} label={`State: ${st.name}`} rows={st.name === 'start' ? 16 : 8} maxLength={60000}
            className="mono-ish" value={st.instructions}
            hint={`${st.instructions.length.toLocaleString()} characters`}
            onChange={(e) => { const next = [...states]; next[i] = { ...st, instructions: e.target.value }; setStates(next); setDirty(true); }} />
        ))}

        <div className="form-actions">
          <Button busy={busy === 'save'} disabled={busy !== null || !dirty} onClick={() => void save()}>Save draft at Sarvam</Button>
          <Button variant="secondary" disabled={busy !== null || dirty} onClick={() => setConfirmCommit(true)}>Commit &amp; publish</Button>
          {dirty && <span className="muted small">Save first, then commit.</span>}
        </div>

        {script.backups.length > 0 && <details className="sarvam-script-backups">
          <summary>Earlier versions saved by DIDM ({script.backups.length})</summary>
          <ul className="card-list">
            {script.backups.map((b, i) => (
              <li className="card" key={`${b.at}-${i}`}>
                <div className="card-main">
                  <h4 className="card-title">Before the change on {new Date(b.at).toLocaleString()}</h4>
                  <p className="card-meta">by {b.by} · {(b.intro ?? '').slice(0, 90)}{(b.intro ?? '').length > 90 ? '…' : ''}</p>
                </div>
                <Button size="sm" variant="secondary" disabled={busy !== null} onClick={() => { fill(script, b); setNotice('Old script loaded into the editor. Press "Save draft at Sarvam" to restore it.'); }}>
                  Load into editor
                </Button>
              </li>
            ))}
          </ul>
        </details>}
      </>}

      <ConfirmDialog
        open={confirmCommit}
        title="Commit and publish this script?"
        confirmLabel="Commit & publish"
        busy={busy === 'commit'}
        onConfirm={() => void commit()}
        onCancel={() => setConfirmCommit(false)}
      >
        <p>Sarvam freezes the current draft as a new version (this cannot be undone at Sarvam), and DIDM switches all calls of this agent to it.</p>
        <TextField label="What changed (optional)" maxLength={500} value={message} onChange={(e) => setMessage(e.target.value)} />
      </ConfirmDialog>
    </section>
  );
}
