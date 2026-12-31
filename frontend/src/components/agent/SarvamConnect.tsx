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
  const [waiting, setWaiting] = useState(false);
  const [pasted, setPasted] = useState('');
  const [error, setError] = useState<string | null>(null);

  async function start() {
    setBusy('start'); setError(null);
    // Open the tab synchronously (popup blockers allow it only inside the click), then point it at Sarvam.
    const tab = window.open('about:blank', '_blank');
    try {
      const out = await api.post<{ authorization_url: string; manual?: boolean }>(orgPath(orgId, '/integrations/sarvam/connect'));
      if (!out.manual) { tab?.close(); window.location.assign(out.authorization_url); return; }
      if (tab) tab.location.href = out.authorization_url; else window.open(out.authorization_url, '_blank');
      setWaiting(true); setPasted('');
    } catch (e) { tab?.close(); setError(errorMessage(e)); } finally { setBusy(null); }
  }

  async function finish() {
    setBusy('finish'); setError(null);
    try {
      await api.post(orgPath(orgId, '/integrations/sarvam/complete'), { url: pasted.trim() });
      setWaiting(false); setPasted(''); onConnected();
    } catch (e) { setError(errorMessage(e)); } finally { setBusy(null); }
  }

  return (
    <div className="sarvam-connect">
      <Button variant="secondary" busy={busy === 'start'} disabled={busy !== null} onClick={() => void start()}>
        {label ?? (connected ? 'Reconnect Sarvam' : 'Connect Sarvam')}
      </Button>
      {waiting && (
        <div className="sarvam-connect-steps">
          <ol>
            <li>A new tab opened with the Sarvam login. Sign in and press <strong>Allow</strong>.</li>
            <li>That tab then shows <em>&ldquo;This site can&apos;t be reached&rdquo;</em>. That is expected.</li>
            <li>Copy the <strong>full address</strong> from that tab&apos;s address bar (it starts with <code>http://127.0.0.1</code>) and paste it below.</li>
          </ol>
          <TextField label="Address from the Sarvam tab" placeholder="http://127.0.0.1:8976/sarvam/callback?code=…&state=…"
            value={pasted} onChange={(e) => setPasted(e.target.value)} autoComplete="off" spellCheck={false} />
          <div className="row">
            <Button busy={busy === 'finish'} disabled={busy !== null || !pasted.includes('code=')} onClick={() => void finish()}>Finish connecting</Button>
            <Button variant="ghost" disabled={busy !== null} onClick={() => setWaiting(false)}>Cancel</Button>
          </div>
          <p className="field-hint">The login code is valid for 10 minutes. If it expires, press Connect Sarvam again.</p>
        </div>
      )}
      <FormError message={error} />
    </div>
  );
}
