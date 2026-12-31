'use client';

import { useState, type ChangeEvent, type DragEvent, type FormEvent } from 'react';
import { api, errorMessage, seg } from '@/lib/api';
import { orgPath } from '@/lib/agents';
import type { MyAgentTrainingProfile, Page, TrainingSession, VarDef } from '@/lib/types';
import { useLoad } from '@/lib/useLoad';
import { Button } from '../Button';
import { EmptyState } from '../EmptyState';
import { FormError, FormSuccess, SelectField, TextAreaField, TextField } from '../Field';
import { Spinner } from '../Spinner';

function bytesToBase64(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let binary = '';
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
}

const RESERVED = new Set(['agent_name', 'user_name', 'trainee_name', 'trainee_training_context', 'user_training_context']);

export function PersonalAgentTraining({ orgId, agentId, variableSchema }: { orgId: string; agentId: string; variableSchema: VarDef[] }) {
  const base = `/my/agents/${seg(agentId)}/training-profile`;
  const profile = useLoad(() => api.get<MyAgentTrainingProfile>(orgPath(orgId, base)), `${orgId}|${agentId}|personal-training`);
  const sessions = useLoad(
    () => api.get<Page<TrainingSession>>(orgPath(orgId, '/my/training/sessions?limit=100')),
    `${orgId}|${agentId}|personal-training-sessions`,
  );
  const delivery = useLoad(
    () => api.get<{ name: string }>(orgPath(orgId, '/training/sarvam-context-variable')),
    `${orgId}|knowledge-delivery`,
  );
  const [instructions, setInstructions] = useState<string | null>(null);
  const [variableValues, setVariableValues] = useState<Record<string, string> | null>(null);
  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [sessionId, setSessionId] = useState('');
  const [dragging, setDragging] = useState(false);
  const [replace, setReplace] = useState(false);
  const [busy, setBusy] = useState<'save' | 'text' | 'pdf' | 'image' | 'transcript' | 'delete' | 'clear' | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  if (profile.loading && !profile.data) return <Spinner label="Loading your agent training" />;
  if (profile.error && !profile.data) return <FormError message={errorMessage(profile.error)} />;
  const data = profile.data;
  if (!data) return null;
  const value = instructions ?? data.instructions;
  const editableVariables = variableSchema.filter((x) => !RESERVED.has(x.name));
  const deliveryReady = Boolean(delivery.data?.name || variableSchema.some((x) =>
    x.name === 'trainee_training_context' || x.name === 'user_training_context'));
  const values = variableValues ?? Object.fromEntries(editableVariables.map((x) => [x.name, String(data.variable_values[x.name] ?? '')]));
  const ownSessions = (sessions.data?.items ?? []).filter((x) => x.agent_id === agentId && x.status === 'completed');
  const resetMessages = () => { setError(null); setNotice(null); };

  async function saveInstructions(e: FormEvent) {
    e.preventDefault(); resetMessages(); setBusy('save');
    try {
      const typedValues: Record<string, unknown> = {};
      editableVariables.forEach((item) => {
        const raw = values[item.name];
        if (raw === '') return;
        if (item.type === 'integer') typedValues[item.name] = Number.parseInt(raw, 10);
        else if (item.type === 'number') typedValues[item.name] = Number(raw);
        else if (item.type === 'boolean') typedValues[item.name] = raw === 'true';
        else typedValues[item.name] = raw;
      });
      await api.put(orgPath(orgId, base), { instructions: value, variable_values: typedValues });
      setInstructions(null); setVariableValues(null);
      setNotice('Instructions saved and ready for your next call.'); profile.reload();
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(null); }
  }

  async function addText(e: FormEvent) {
    e.preventDefault(); resetMessages(); setBusy('text');
    try {
      await api.post(orgPath(orgId, `${base}/text`), { title, text, replace });
      setTitle(''); setText(''); setNotice(replace ? 'Old knowledge removed. Only this text will be sent from the next call.' : 'Training text added.'); setReplace(false); profile.reload();
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(null); }
  }

  async function addFile(file: File) {
    resetMessages();
    const extension = file.name.split('.').pop()?.toLowerCase();
    const isPdf = file.type === 'application/pdf' || extension === 'pdf';
    const isText = file.type.startsWith('text/') || extension === 'txt' || extension === 'md';
    const isImage = ['image/jpeg', 'image/png', 'image/webp'].includes(file.type)
      || ['jpg', 'jpeg', 'png', 'webp'].includes(extension ?? '');
    if (!isPdf && !isText && !isImage) return setError('Use a PDF, image, TXT or Markdown file.');
    if (file.size > 5_000_000) return setError('Choose a file no larger than 5 MB.');
    setBusy(isPdf ? 'pdf' : isImage ? 'image' : 'text');
    try {
      if (isPdf) {
        await api.post(orgPath(orgId, `${base}/pdf`), { filename: file.name, content_base64: bytesToBase64(await file.arrayBuffer()), replace });
        setNotice('PDF ready. Its extracted text will be sent to Sarvam on your next call.');
      } else if (isImage) {
        await api.post(orgPath(orgId, `${base}/image`), { filename: file.name, content_base64: bytesToBase64(await file.arrayBuffer()), replace });
        setNotice('Image ready. Its detected text will be sent to Sarvam on your next call.');
      } else {
        const content = (await file.text()).trim();
        if (!content) { setError('This text file is empty.'); return; }
        if (content.length > 30000) { setError('Text files can contain at most 30,000 characters.'); return; }
        await api.post(orgPath(orgId, `${base}/text`), { title: file.name, text: content, replace });
        setNotice('Text file ready. It will be sent to Sarvam on your next call.');
      }
      setReplace(false); profile.reload();
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(null); }
  }

  async function uploadFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]; e.target.value = '';
    if (file) await addFile(file);
  }

  async function dropFile(e: DragEvent<HTMLLabelElement>) {
    e.preventDefault(); setDragging(false);
    const file = e.dataTransfer.files?.[0];
    if (file) await addFile(file);
  }

  async function importTranscript() {
    if (!sessionId) return;
    resetMessages(); setBusy('transcript');
    try {
      await api.post(orgPath(orgId, `${base}/transcript`), { session_id: sessionId, replace });
      setSessionId(''); setReplace(false); setNotice('Your call transcript was added.'); profile.reload();
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(null); }
  }

  async function remove(sourceId: string) {
    resetMessages(); setBusy('delete');
    try {
      await api.delete(orgPath(orgId, `${base}/sources/${seg(sourceId)}`));
      setNotice('Training source removed.'); profile.reload();
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(null); }
  }

  async function clearAll() {
    if (!window.confirm(`Remove all ${data?.sources.length ?? 0} knowledge sources? The agent will forget them from your next call. Your instructions above stay.`)) return;
    resetMessages(); setBusy('clear');
    try {
      await api.delete(orgPath(orgId, `${base}/sources`));
      setNotice('All knowledge removed. The agent will not use it from your next call.'); profile.reload();
    } catch (err) { setError(errorMessage(err)); } finally { setBusy(null); }
  }

  const newestFirst = [...data.sources].reverse();

  return <section className="panel" aria-labelledby="personal-agent-training">
    <h2 id="personal-agent-training" className="panel-title">Train your assigned agent</h2>
    <p className="muted">These instructions and sources apply only to your calls with this assigned agent. They do not change anyone else&apos;s agent.</p>
    <p className="field-hint">Add what the agent should know or how it should behave. DIDM prepares and sends it automatically when a new call starts.</p>
    {!deliveryReady && !delivery.loading && <div className="alert alert-warn"><strong>Saved content is waiting for one-time agent setup.</strong> An organization owner needs to connect knowledge delivery before calls can use it.</div>}
    <FormError message={error} /><FormSuccess message={notice} />
    <form className="form form-wide" onSubmit={saveInstructions}>
      <TextAreaField label="Personal agent instructions" rows={6} maxLength={10000} value={value} onChange={(e) => setInstructions(e.target.value)} hint="Tell the agent how to behave with you, what to practise and which language or difficulty to use." />
      {editableVariables.length > 0 && <fieldset className="fieldset">
        <legend>My call variables</legend>
        <p className="field-hint">These values override scenario defaults only for your calls. Empty uses the scenario or agent default.</p>
        <div className="form-grid">
          {editableVariables.map((item) => item.type === 'enum' ? <SelectField
            key={item.name} label={item.name} value={values[item.name] ?? ''}
            options={[{ value: '', label: 'Use default' }, ...(item.options ?? []).map((x) => ({ value: x, label: x }))]}
            onChange={(e) => setVariableValues({ ...values, [item.name]: e.target.value })}
          /> : item.type === 'boolean' ? <SelectField
            key={item.name} label={item.name} value={values[item.name] ?? ''}
            options={[{ value: '', label: 'Use default' }, { value: 'true', label: 'Yes' }, { value: 'false', label: 'No' }]}
            onChange={(e) => setVariableValues({ ...values, [item.name]: e.target.value })}
          /> : <TextField
            key={item.name} label={item.name} value={values[item.name] ?? ''}
            type={item.type === 'number' || item.type === 'integer' ? 'number' : 'text'}
            step={item.type === 'integer' ? 1 : item.type === 'number' ? 'any' : undefined}
            maxLength={item.type === 'string' ? item.max_length : undefined}
            hint={item.description}
            onChange={(e) => setVariableValues({ ...values, [item.name]: e.target.value })}
          />)}
        </div>
      </fieldset>}
      {editableVariables.length === 0 && <p className="field-hint">This agent has no editable call variables yet. An owner can add them to a new agent-version draft.</p>}
      <Button type="submit" busy={busy === 'save'} disabled={busy !== null}>Save instructions</Button>
    </form>
    <hr />
    <section className="knowledge-add" aria-labelledby="add-training-knowledge">
      <div>
        <h3 id="add-training-knowledge">Add knowledge for your agent</h3>
        <p className="muted">Paste information or upload a file. We detect its type and prepare it for Sarvam automatically.</p>
      </div>
      <label
        className={`knowledge-dropzone${dragging ? ' knowledge-dropzone-active' : ''}`}
        onDragEnter={(e) => { e.preventDefault(); setDragging(true); }}
        onDragOver={(e) => e.preventDefault()}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => void dropFile(e)}
      >
        <span className="knowledge-dropzone-icon" aria-hidden="true">↑</span>
        <strong>{busy === 'pdf' ? 'Reading PDF…' : busy === 'image' ? 'Reading image text…' : 'Drop a PDF, image, TXT or Markdown file here'}</strong>
        <span className="field-hint">or click to choose · maximum 5 MB</span>
        <input className="sr-only" type="file" accept="application/pdf,image/jpeg,image/png,image/webp,text/plain,text/markdown,.pdf,.jpg,.jpeg,.png,.webp,.txt,.md" disabled={busy !== null} onChange={(e) => void uploadFile(e)} />
      </label>
      <label className="checkbox-row knowledge-replace">
        <input type="checkbox" checked={replace} disabled={busy !== null} onChange={(e) => setReplace(e.target.checked)} />
        <span><strong>Forget older knowledge</strong> — the next text, file or transcript you add replaces everything listed below.{data.sources.length > 0 && ` (${data.sources.length} saved now)`}</span>
      </label>
      <div className="knowledge-divider"><span>or paste text</span></div>
      <form className="form form-wide" onSubmit={addText}>
        <TextField label="Title" maxLength={200} placeholder="Example: Fees and admission rules" value={title} onChange={(e) => setTitle(e.target.value)} />
        <TextAreaField label="Information for the agent" rows={6} maxLength={30000} value={text} onChange={(e) => setText(e.target.value)} />
        <Button type="submit" busy={busy === 'text'} disabled={busy !== null || !title.trim() || !text.trim()}>{replace ? 'Replace agent knowledge' : 'Add to agent knowledge'}</Button>
      </form>
    </section>
    <div className="form form-wide">
      <SelectField label="Use one of your completed calls" value={sessionId} onChange={(e) => setSessionId(e.target.value)} options={[
        { value: '', label: ownSessions.length ? 'Choose a call transcript' : 'No completed calls available' },
        ...ownSessions.map((x) => ({ value: x.id, label: `${new Date(x.created_at).toLocaleDateString()} · ${x.scenario_name ?? 'Practice call'}` })),
      ]} />
      <Button variant="secondary" busy={busy === 'transcript'} disabled={busy !== null || !sessionId} onClick={() => void importTranscript()}>Add transcript</Button>
    </div>
    <div className="knowledge-list-head">
      <h3>{deliveryReady ? 'Ready for the next call' : 'Saved — waiting for agent setup'} <span className={`badge ${deliveryReady ? 'badge-ok' : 'badge-warn'}`}>{data.sources.length}</span></h3>
      {data.sources.length > 1 && <Button size="sm" variant="danger" busy={busy === 'clear'} disabled={busy !== null} onClick={() => void clearAll()}>Remove all</Button>}
    </div>
    <p className="field-hint">Everything listed here is sent on every call. To make the agent forget something, remove it here: writing &ldquo;forget the old one&rdquo; in a new source does not work while the old source is still listed. The newest source wins when two disagree.</p>
    {data.sources.length === 0 ? <EmptyState title="No personal training sources yet." /> : <ul className="card-list">
      {newestFirst.map((source, i) => <li className="card" key={source.id}><div className="card-main">
        <h4 className="card-title">{source.title} {i === 0 && data.sources.length > 1 && <span className="badge badge-ok">Newest · wins on conflict</span>}</h4>
        <p className="card-meta"><span className="badge">{source.kind}</span> · {source.text.length.toLocaleString()} characters{source.created_at ? ` · added ${new Date(source.created_at).toLocaleString()}` : ''}</p>
        <p className="muted small knowledge-preview">{source.text.slice(0, 160)}{source.text.length > 160 ? '…' : ''}</p>
      </div><Button size="sm" variant="danger" disabled={busy !== null} onClick={() => void remove(source.id)}>Remove</Button></li>)}
    </ul>}
  </section>;
}
