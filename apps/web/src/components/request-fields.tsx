'use client';

import type { RequestSetup } from '@/lib/request-setup';

export function RequestFields({
  id,
  setup,
  profile,
  policyRef,
  prompt,
  onChange,
  disabled = false,
}: {
  id: string;
  setup?: RequestSetup;
  profile: string;
  policyRef: string;
  prompt: string;
  disabled?: boolean;
  onChange: (fields: { profile?: string; policyRef?: string; prompt?: string }) => void;
}) {
  return (
    <>
      {setup?.applications.length ? (
        <div className="heimdall-field">
          <label htmlFor={`${id}-application`}>Use an application’s configuration</label>
          <select
            id={`${id}-application`}
            defaultValue=""
            disabled={disabled}
            onChange={(event) => {
              const application = setup.applications.find(
                (app) => app.applicationId === event.target.value,
              );
              if (application)
                onChange({
                  profile: application.profile,
                  policyRef: application.policyVersion ?? '',
                });
            }}
          >
            <option value="">Choose configuration</option>
            {setup.applications
              .filter((app) => app.status === 'active')
              .map((app) => (
                <option key={app.applicationId} value={app.applicationId}>
                  {app.name} · {app.profile}
                </option>
              ))}
          </select>
          <small>
            Copies profile and bound policy only. Use a key issued for this application; choosing
            here does not change the key’s scope.
          </small>
        </div>
      ) : null}
      <div className="heimdall-field">
        <label htmlFor={`${id}-profile`}>Application profile</label>
        <select
          id={`${id}-profile`}
          name="applicationProfile"
          value={profile}
          disabled={disabled}
          onChange={(event) => onChange({ profile: event.target.value })}
        >
          <option value="coding-agent">Coding agent</option>
          <option value="chat">Chat</option>
          <option value="rag">RAG</option>
        </select>
      </div>
      <div className="heimdall-field">
        <label htmlFor={`${id}-policy`}>Policy reference</label>
        <input
          id={`${id}-policy`}
          name="policyRef"
          value={policyRef}
          onChange={(event) => onChange({ policyRef: event.target.value })}
          list={`${id}-policies`}
          required
          maxLength={128}
          disabled={disabled}
          aria-describedby={`${id}-policy-help`}
        />
        <datalist id={`${id}-policies`}>
          {setup?.policies.map((policy) => (
            <option key={policy.version} value={policy.version}>
              {policy.active ? 'Active version' : 'Published version'}
            </option>
          ))}
        </datalist>
        <small id={`${id}-policy-help`}>
          Use a published version from this workspace. The gateway checks it against the application
          key and platform restrictions.
        </small>
      </div>
      <div className="heimdall-field">
        <label htmlFor={`${id}-prompt`}>Prompt</label>
        <textarea
          id={`${id}-prompt`}
          name="prompt"
          value={prompt}
          onChange={(event) => onChange({ prompt: event.target.value })}
          required
          rows={4}
          disabled={disabled}
        />
        <button
          type="button"
          className="heimdall-auth-link"
          disabled={disabled}
          onClick={() =>
            onChange({
              prompt:
                profile === 'coding-agent'
                  ? 'Explain how to test a function that removes duplicate entries while preserving their order. Do not execute any tools.'
                  : profile === 'rag'
                    ? 'Using only this context: Heimdall selects tools; the application executes them. Who executes tool calls?'
                    : 'Explain in two sentences how an application uses a model gateway.',
            })
          }
        >
          Use a sample prompt
        </button>
      </div>
    </>
  );
}
