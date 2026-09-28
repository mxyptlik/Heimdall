'use client';

import { useEffect, useRef, useState } from 'react';

function objectRule(raw: string): Record<string, unknown> | null {
  try {
    const parsed: unknown = JSON.parse(raw);
    return parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

/** Structured candidate restrictions preserve all other stored fields; server owns policy validity. */
export function PolicyRuleEditor({ initialRule }: { initialRule: unknown }) {
  const [raw, setRaw] = useState(JSON.stringify(initialRule ?? {}, null, 2));
  const initial = objectRule(JSON.stringify(initialRule ?? {}));
  const [candidateInputs, setCandidateInputs] = useState({
    allowlist: Array.isArray(initial?.allowlist) ? initial.allowlist.join(', ') : '',
    deniedCandidates: Array.isArray(initial?.deniedCandidates)
      ? initial.deniedCandidates.join(', ')
      : '',
  });
  const editorRef = useRef<HTMLTextAreaElement>(null);
  const rule = objectRule(raw);
  useEffect(() => {
    editorRef.current?.setCustomValidity(rule ? '' : 'Enter a JSON object for the policy rule.');
  }, [raw]);
  function candidates(field: 'allowlist' | 'deniedCandidates', value: string) {
    if (!rule) return;
    setCandidateInputs((previous) => ({ ...previous, [field]: value }));
    const next = { ...rule };
    const ids = value
      .split(',')
      .map((id) => id.trim())
      .filter(Boolean);
    if (ids.length) next[field] = [...new Set(ids)];
    else delete next[field];
    setRaw(JSON.stringify(next, null, 2));
  }
  return (
    <div className="heimdall-policy-editor">
      <p>
        A version is an immutable rule snapshot. Start from the stored rule below, narrow candidate
        access if needed, then review the JSON before publishing. The server checks platform
        restrictions and rejects widening.
      </p>
      <fieldset disabled={!rule}>
        <legend>Candidate restrictions</legend>
        <div className="heimdall-field">
          <label htmlFor="policy-allowlist">Allowed candidate IDs (comma separated)</label>
          <input
            id="policy-allowlist"
            value={candidateInputs.allowlist}
            onChange={(event) => candidates('allowlist', event.target.value)}
            aria-describedby="policy-allowlist-help"
          />
          <small id="policy-allowlist-help">
            Use exact IDs from the model catalog. Leaving this unset inherits platform candidate
            restrictions; it does not bypass them.
          </small>
        </div>
        <div className="heimdall-field">
          <label htmlFor="policy-denials">Denied candidate IDs (comma separated)</label>
          <input
            id="policy-denials"
            value={candidateInputs.deniedCandidates}
            onChange={(event) => candidates('deniedCandidates', event.target.value)}
          />
          <small>Explicit denials are combined with inherited denials.</small>
        </div>
      </fieldset>
      <div className="heimdall-field">
        <label htmlFor="policy-rule">Review rule (JSON)</label>
        <textarea
          ref={editorRef}
          id="policy-rule"
          name="rule"
          required
          rows={10}
          value={raw}
          onChange={(event) => {
            setRaw(event.target.value);
            const next = objectRule(event.target.value);
            if (next)
              setCandidateInputs({
                allowlist: Array.isArray(next.allowlist) ? next.allowlist.join(', ') : '',
                deniedCandidates: Array.isArray(next.deniedCandidates)
                  ? next.deniedCandidates.join(', ')
                  : '',
              });
          }}
          aria-invalid={!rule || undefined}
          aria-describedby="policy-rule-help"
        />
        <small id="policy-rule-help">
          Keep other fields when editing an existing version. Advanced quality, latency, egress and
          budget fields follow the documented policy contract. An empty object inherits the platform
          baseline; it does not establish model readiness.
        </small>
        {!rule ? (
          <p role="alert">The rule must be a JSON object. Correct it before publishing.</p>
        ) : null}
      </div>
      <a href="/docs/concepts/policies">Policy fields and restrictions</a>
    </div>
  );
}
