// Onboarding projection (FE036). Pure and total: the checklist is derived from
// real state the gateway already holds, never from a client-side "completed"
// flag. In particular the "verified request" milestone can only be satisfied by
// a server-observed invocation; a demo click or a mock payment never counts.
import { can, type Role } from '../../identity/public.js';

export interface OnboardingState {
  readonly hasWorkspace: boolean;
  readonly hasApplication: boolean;
  readonly hasPublishedPolicy: boolean;
  readonly hasApiKey: boolean;
  readonly hasRequested: boolean;
  readonly hasProviderConnection: boolean;
}

export type OnboardingStepId =
  | 'workspace'
  | 'application'
  | 'policy'
  | 'key'
  | 'connection'
  | 'request';

export interface OnboardingStep {
  readonly id: OnboardingStepId;
  readonly title: string;
  readonly done: boolean;
  /** The concrete next action, or null when the step is complete. */
  readonly action: string | null;
  /** Where the user goes; a console route only when a real control exists. */
  readonly href: string | null;
  /** True when an operator, not the customer, must act. */
  readonly operatorAction: boolean;
}

export interface OnboardingProgress {
  readonly steps: readonly OnboardingStep[];
  readonly completed: number;
  readonly total: number;
  /** The first incomplete step, or null when everything is done. */
  readonly nextStep: OnboardingStepId | null;
  /**
   * True only when a real authorized request was observed server-side. A
   * synthetic walkthrough leaves this false and is labelled as such.
   */
  readonly liveVerified: boolean;
  readonly canResume: boolean;
}

/**
 * Derive the checklist. `hasRequested` must come from the durable activity
 * store, not from a client flag; that is what makes the final step trustworthy.
 */
export function projectOnboarding(state: OnboardingState, role: Role): OnboardingProgress {
  const canWrite = can(role, 'application:write');
  const canPublish = can(role, 'policy:publish');
  const canKey = can(role, 'key:write');
  const canConnection = can(role, 'connection:write');

  const steps: OnboardingStep[] = [
    {
      id: 'workspace',
      title: 'Create a workspace',
      done: state.hasWorkspace,
      action: state.hasWorkspace ? null : 'Create a workspace to hold your applications and keys.',
      href: state.hasWorkspace ? null : '/console',
      operatorAction: false,
    },
    {
      id: 'application',
      title: 'Create an application',
      done: state.hasApplication,
      action: state.hasApplication
        ? null
        : canWrite
          ? 'Create an application and choose a workload profile.'
          : 'Ask a workspace admin to create an application.',
      href: state.hasApplication ? null : '/console/applications',
      operatorAction: !state.hasApplication && !canWrite,
    },
    {
      id: 'policy',
      title: 'Publish a policy version',
      done: state.hasPublishedPolicy,
      action: state.hasPublishedPolicy
        ? null
        : canPublish
          ? 'Publish a policy version. A workspace policy can only narrow the platform baseline.'
          : 'Ask a workspace admin to publish a policy.',
      href: state.hasPublishedPolicy ? null : '/console/policies',
      operatorAction: !state.hasPublishedPolicy && !canPublish,
    },
    {
      id: 'key',
      title: 'Issue a scoped API key',
      done: state.hasApiKey,
      action: state.hasApiKey
        ? null
        : canKey
          ? 'Issue a key. The secret is shown once; store it server-side.'
          : 'Ask a workspace admin to issue a key.',
      href: state.hasApiKey ? null : '/console/keys',
      operatorAction: !state.hasApiKey && !canKey,
    },
    {
      id: 'connection',
      title: 'Connect a model provider',
      done: state.hasProviderConnection,
      action: state.hasProviderConnection
        ? null
        : canConnection
          ? 'Add a provider connection (BYOK). Without one, live inference is correctly reported as not ready.'
          : 'Ask a workspace admin to add a provider connection.',
      href: state.hasProviderConnection ? null : '/console/connections',
      operatorAction: !state.hasProviderConnection && !canConnection,
    },
    {
      id: 'request',
      title: 'Make a verified request',
      done: state.hasRequested,
      action: state.hasRequested
        ? null
        : 'Send a request with your key from your server. The step completes when the gateway records it.',
      href: state.hasRequested ? null : '/console/playground',
      operatorAction: false,
    },
  ];

  const completed = steps.filter((step) => step.done).length;
  const next = steps.find((step) => !step.done) ?? null;
  return {
    steps,
    completed,
    total: steps.length,
    nextStep: next?.id ?? null,
    // The only trustworthy signal: a request the server actually recorded.
    liveVerified: state.hasRequested,
    // Progress is resumable as long as at least one step is done and one remains.
    canResume: completed > 0 && completed < steps.length,
  };
}
