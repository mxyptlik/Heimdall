'use client';

import { useEffect, useRef, useState } from 'react';
import { RequestExport } from './request-export';
import { RequestFields } from './request-fields';
import type { RequestSetup } from '@/lib/request-setup';
import { presentInvocation } from '@/lib/invocation-presentation';
import {
  parseStreamFrames,
  terminalState,
  type StreamLine,
  type TerminalState,
} from '@/lib/stream-frames';

type Phase = 'idle' | 'connecting' | 'streaming' | 'stopped' | 'done' | 'error';

/**
 * Streaming playground (FE047). It opens a Server-Sent Events request to the
 * native endpoint from the browser using a key the user supplies for this session
 * only, renders each frame as it arrives, and offers a real stop control that
 * aborts the request. An interrupted stream keeps whatever was delivered and is
 * labelled as stopped rather than presented as a completed answer.
 *
 * The key lives in component state for the life of the tab: it is never written to
 * storage, never put in the URL, and never sent anywhere except the gateway.
 */
export function PlaygroundComposer({
  setup,
  initialMode = 'json',
}: {
  setup?: RequestSetup;
  initialMode?: 'json' | 'stream';
}) {
  const [mode, setMode] = useState(initialMode);
  const [apiKey, setApiKey] = useState('');
  const [applicationProfile, setApplicationProfile] = useState('coding-agent');
  const [policyRef, setPolicyRef] = useState('');
  const [prompt, setPrompt] = useState('');
  const [phase, setPhase] = useState<Phase>('idle');
  const [lines, setLines] = useState<StreamLine[]>([]);
  const [note, setNote] = useState('');
  const busy = phase === 'connecting' || phase === 'streaming';
  const unavailable = setup?.readiness?.inferenceReady === false;
  const controllerRef = useRef<AbortController | null>(null);
  useEffect(() => () => controllerRef.current?.abort(), []);

  async function start(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (controllerRef.current || unavailable) return;
    if (apiKey === '' || policyRef === '' || prompt === '') {
      setPhase('error');
      setNote('A key, a policy reference and a prompt are all required.');
      return;
    }
    setLines([]);
    setNote('');
    setPhase('connecting');
    const controller = new AbortController();
    controllerRef.current = controller;
    let terminal: TerminalState | null = null;
    let displayedCharacters = 0;
    let displayedEvents = 0;
    let displayLimitMessage: string | null = null;
    try {
      const base = process.env.NEXT_PUBLIC_HEIMDALL_BASE_URL ?? '';
      const response = await fetch(`${base}/v1/invocations`, {
        method: 'POST',
        headers: {
          authorization: `Bearer ${apiKey}`,
          'content-type': 'application/json',
          accept: mode === 'stream' ? 'text/event-stream' : 'application/json',
        },
        body: JSON.stringify({
          routeRequest: {
            applicationProfile,
            policyRef,
            messages: [{ role: 'user', content: [{ type: 'text', text: prompt }] }],
          },
          stream: mode === 'stream',
          idempotencyKey: crypto.randomUUID(),
        }),
        signal: controller.signal,
      });
      if (!response.ok) {
        const failure = (await response.json().catch(() => ({}))) as {
          error?: { code?: string; message?: string };
        };
        setPhase('error');
        setNote(
          `The gateway refused this request (HTTP ${response.status})${failure.error?.code ? `: ${failure.error.code}` : ''}. ${failure.error?.message ?? 'Check the policy, key and workspace readiness.'} No retry was started.`,
        );
        return;
      }
      if (mode === 'json') {
        const result = presentInvocation(await response.json());
        setLines(result.text ? [{ kind: 'text', text: result.text, payload: {} }] : []);
        setPhase(
          result.status === 'completed' ? 'done' : result.status === 'failed' ? 'error' : 'stopped',
        );
        setNote(
          `${result.message}${result.candidateId ? ` Candidate: ${result.candidateId}.` : ''}${result.uncertain ? ' This attempt may have incurred a charge.' : ''}`,
        );
        return;
      }
      if (response.body === null) throw new Error('The gateway returned no stream body.');
      setPhase('streaming');
      setNote('Receiving response. You can stop at any time.');
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parsed = parseStreamFrames(buffer);
        buffer = parsed.carry;
        for (const line of parsed.lines) {
          displayedEvents += 1;
          displayedCharacters += line.text.length;
          if (displayedCharacters > 2 * 1024 * 1024 || displayedEvents > 10000) {
            displayLimitMessage =
              'The response exceeded the playground display limit. Delivered output is incomplete; no retry was started.';
            controller.abort();
            await reader.cancel();
            throw new Error(displayLimitMessage);
          }
          terminal = terminalState(line) ?? terminal;
        }
        setLines((prev) => [...prev, ...parsed.lines]);
      }
      // A completed read without a terminal frame is labelled as such: the stream
      // may have been cut by a proxy, which must not look like a clean finish.
      setPhase(terminal?.phase ?? 'stopped');
      setNote(
        terminal?.note ??
          'The stream ended without a terminal frame; treat the output as incomplete.',
      );
    } catch (error) {
      if (controller.signal.aborted) {
        setPhase('stopped');
        setNote(
          displayLimitMessage ??
            'Stopped by you. Delivered output is kept and is incomplete. The provider may have started and charged this attempt; check activity before retrying.',
        );
      } else {
        setPhase('error');
        setNote(
          `${error instanceof Error ? error.message : 'The request failed.'} Delivery could not be confirmed and may have incurred a charge. Check activity before deciding to submit a new request; no retry was started.`,
        );
      }
    } finally {
      if (controllerRef.current === controller) controllerRef.current = null;
      setApiKey('');
    }
  }

  function stop() {
    controllerRef.current?.abort();
  }

  return (
    <section className="heimdall-card" aria-labelledby="stream-heading">
      <h2 id="stream-heading">Compose a request</h2>
      <p>
        Choose a complete response or streaming output. Both use the same request. The key stays in
        this tab and is cleared after each attempt; nothing runs until you submit.
      </p>
      <form onSubmit={start} className="heimdall-inline-form">
        <div className="heimdall-field">
          <label htmlFor="stream-key">Gateway API key (this session only)</label>
          <input
            id="stream-key"
            type="password"
            autoComplete="off"
            spellCheck={false}
            disabled={busy}
            value={apiKey}
            onChange={(event) => setApiKey(event.target.value)}
            required
          />
        </div>
        <RequestFields
          id="stream"
          setup={setup}
          profile={applicationProfile}
          policyRef={policyRef}
          prompt={prompt}
          disabled={busy}
          onChange={(fields) => {
            if (fields.profile !== undefined) setApplicationProfile(fields.profile);
            if (fields.policyRef !== undefined) setPolicyRef(fields.policyRef);
            if (fields.prompt !== undefined) setPrompt(fields.prompt);
          }}
        />
        <div className="heimdall-field">
          <label htmlFor="playground-output-mode">Output mode</label>
          <select
            id="playground-output-mode"
            value={mode}
            disabled={busy}
            onChange={(event) => setMode(event.target.value as 'json' | 'stream')}
          >
            <option value="json">Complete response</option>
            <option value="stream">Stream as it arrives</option>
          </select>
        </div>
        <button type="submit" disabled={busy || unavailable} aria-busy={busy || undefined}>
          {busy ? 'Receiving…' : mode === 'stream' ? 'Start stream' : 'Invoke (live)'}
        </button>
        <button type="button" onClick={stop} disabled={!busy}>
          Stop
        </button>
      </form>
      <RequestExport request={{ applicationProfile, policyRef, prompt }} mode={mode} />

      <p role={phase === 'error' ? 'alert' : 'status'} aria-live="polite">
        {phase === 'idle'
          ? unavailable
            ? 'Live invocation is disabled until workspace readiness is resolved. You can still prepare the request and export it.'
            : 'Ready to compose. No request has been submitted.'
          : note}
      </p>

      {lines.some((line) => line.kind === 'text') ? (
        <div className="heimdall-stream-output">
          <h3>Response</h3>
          <pre tabIndex={0}>
            <code>
              {lines
                .filter((line) => line.kind === 'text')
                .map((line) => line.text)
                .join('')}
            </code>
          </pre>
        </div>
      ) : null}
      {lines.length > 0 ? (
        <details className="heimdall-event-inspector">
          <summary>Inspect stream events ({lines.length})</summary>
          <ol className="heimdall-thread">
            {lines.map((line, index) => (
              <li key={`${line.kind}-${index}`}>
                <p className="heimdall-thread-meta">{line.kind}</p>
                <p>{line.text}</p>
              </li>
            ))}
          </ol>
        </details>
      ) : null}
    </section>
  );
}

/** Compatibility entry point for existing stream consumers. */
export function PlaygroundStream() {
  return <PlaygroundComposer initialMode="stream" />;
}
