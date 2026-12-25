'use client';

import { useState } from 'react';
import type { ConnectionPolicy, ConnectionProfile, ModelPolicy } from '@/lib/connection-controls';
import {
  DEFAULT_CONNECTION_POLICY,
  DEFAULT_MODEL_POLICY,
  FIXTURE_CONNECTIONS,
  FIXTURE_MODELS,
  FIXTURE_PROVIDERS,
  summarizeConnectionPolicy,
  summarizeModelPolicy,
  validateConnectionPolicy,
  validateModelPolicy,
} from '@/lib/connection-controls';
import { ModelTree } from './model-tree';
import { ProviderControls } from './provider-controls';

export function ConnectionControlsPrototype() {
  const [modelPolicy, setModelPolicy] = useState<ModelPolicy>(DEFAULT_MODEL_POLICY);
  const [connectionPolicy, setConnectionPolicy] =
    useState<ConnectionPolicy>(DEFAULT_CONNECTION_POLICY);
  const [connections, setConnections] = useState<readonly ConnectionProfile[]>(FIXTURE_CONNECTIONS);
  const modelErrors = validateModelPolicy(modelPolicy, FIXTURE_MODELS);
  const connectionErrors = validateConnectionPolicy(connectionPolicy, connections);
  const policyJson = {
    model_mode: modelPolicy.model_mode,
    models: modelPolicy.models,
    pinned_model: modelPolicy.pinned_model,
    provider_mode: connectionPolicy.provider_mode,
    allowed_providers: connectionPolicy.allowed_providers,
    allowed_connections: connectionPolicy.allowed_connections,
    preferred_connection: connectionPolicy.preferred_connection,
    sticky_connection: connectionPolicy.sticky_connection,
    connections,
  };

  return (
    <div className="grid gap-8">
      <header className="grid gap-1">
        <h1>Model and connection controls</h1>
        <p className="hd-hint">
          Prototype with example data. Nothing is saved, and no request is sent.
        </p>
      </header>
      <ModelTree models={FIXTURE_MODELS} value={modelPolicy} onChange={setModelPolicy} />
      <ProviderControls
        providers={FIXTURE_PROVIDERS}
        connections={FIXTURE_CONNECTIONS}
        connectionValue={connections}
        onConnectionsChange={setConnections}
        value={connectionPolicy}
        onChange={setConnectionPolicy}
      />
      <section className="hd-panel grid gap-3" aria-labelledby="connection-controls-summary">
        <h2 id="connection-controls-summary">Resulting policy</h2>
        <ul className="m-0 list-disc pl-5">
          <li>{summarizeModelPolicy(modelPolicy, FIXTURE_MODELS)}</li>
          <li>{summarizeConnectionPolicy(connectionPolicy, connections)}</li>
        </ul>
        <p role="status" className="hd-hint">
          {modelErrors.length + connectionErrors.length > 0
            ? `This policy needs ${modelErrors.length + connectionErrors.length} more ${
                modelErrors.length + connectionErrors.length === 1 ? 'choice' : 'choices'
              }.`
            : 'The policy is valid and ready to send to the API.'}
        </p>
        <pre aria-label="Policy JSON" className="hd-code">
          <code>{JSON.stringify(policyJson, null, 2)}</code>
        </pre>
      </section>
    </div>
  );
}
