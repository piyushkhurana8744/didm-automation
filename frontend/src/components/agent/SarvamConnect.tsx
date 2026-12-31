'use client';

import { useState } from 'react';
import { api, errorMessage } from '@/lib/api';
import { orgPath } from '@/lib/agents';
import { Button } from '../Button';
import { FormError, TextField } from '../Field';

/**
 * Connect DIDM to Sarvam. Sarvam only accepts loopback redirects for hosted apps, so after approving, the
 * browser lands on an http://127.0.0.1 page that does not load; the user pastes that address here.
 * If Sarvam ever allow-lists DIDM's own callback, the server returns manual=false and the normal redirect is used.
 */
export function SarvamConnect({ orgId, connected, onConnected, label }: {
  orgId: string; connected?: boolean; onConnected: () => void; label?: string;
}) {
  const [busy, setBusy] = useState<'start' | 'finish' | null>(null);
  const [loginUrl, setLoginUrl] = useState<string | null>(null);
  const [pasted, setPasted] = useState('');
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setBusy('start'); setError(null);
    try {
      const out = await api.post<{ authorization_url: string; manual?: boolean }>(orgPath(orgId, '/integrations/sarvam/connect'));
      if (!out.manual) { window.location.assign(out.authorization_url); return; }
      // Shown as a real link: popup blockers stop tabs opened from code, never a link the user clicks.
      setLoginUrl(out.authorization_url); setPasted('');
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(null); }
  }

  async function finish() {
    setBusy('finish'); setError(null);
    try {
      await api.post(orgPath(orgId, '/integrations/sarvam/complete'), { url: pasted.trim() });
      setLoginUrl(null); setPasted(''); onConnected();
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(null); }
  }

  return (
    <div className="sarvam-connect">
      <Button variant="secondary" busy={busy === 'start'} disabled={busy !== null} onClick={() => void start()}>
        {label ?? (connected ? 'Reconnect Sarvam' : 'Connect Sarvam')}
      </Button>
      {loginUrl && (
        <div className="sarvam-connect-steps">
          <ol>
            <li>
              <a className="btn btn-primary btn-sm" href={loginUrl} target="_blank" rel="noopener noreferrer">Open Sarvam login ↗</a>
              <br />Sign in there and press <strong>Allow</strong>.
            </li>
            <li>That tab then shows <em>&ldquo;This site can&apos;t be reached&rdquo;</em>. That is expected.</li>
            <li>Copy the <strong>full address</strong> from that tab&apos;s address bar (it starts with <code>http://127.0.0.1</code>) and paste it below.</li>
          </ol>
          <TextField label="Address from the Sarvam tab" placeholder="http://127.0.0.1:8976/sarvam/callback?code=…&state=…"
            value={pasted} onChange={(e) => setPasted(e.target.value)} autoComplete="off" spellCheck={false} />
          <div className="row">
            <Button busy={busy === 'finish'} disabled={busy !== null || !pasted.includes('code=')} onClick={() => void finish()}>Finish connecting</Button>
            <Button variant="ghost" disabled={busy !== null} onClick={() => setLoginUrl(null)}>Cancel</Button>
          </div>
          <p className="field-hint">The login code is valid for 10 minutes. If it expires, press Connect Sarvam again.</p>
        </div>
      )}
      <FormError message={error} />
    </div>
  );
}
