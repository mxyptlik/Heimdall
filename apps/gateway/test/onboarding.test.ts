// FE036: the onboarding projection. The point of this test is the honesty rule:
// the "verified request" milestone is derived from server-observed state, so a
// synthetic walkthrough through the other steps cannot mark it complete, and a
// viewer or developer is told which action belongs to someone else.
import { describe, expect, it } from 'vitest';
import { projectOnboarding, type OnboardingState } from '../src/modules/readiness/public.js';

const EMPTY: OnboardingState = {
  hasWorkspace: true,
  hasApplication: false,
  hasPublishedPolicy: false,
  hasApiKey: false,
  hasRequested: false,
  hasProviderConnection: false,
};

describe('onboarding projection (FE036)', () => {
  it('never reports a verified request without server-observed evidence', () => {
    const progress = projectOnboarding(EMPTY, 'owner');
    expect(progress.liveVerified).toBe(false);
    const requestStep = progress.steps.find((step) => step.id === 'request');
    expect(requestStep?.done).toBe(false);
  });

  it('completes the request step only when the activity store recorded one', () => {
    const progress = projectOnboarding({ ...EMPTY, hasRequested: true }, 'owner');
    expect(progress.liveVerified).toBe(true);
    expect(progress.steps.find((step) => step.id === 'request')?.done).toBe(true);
  });

  it('orders the steps and reports the first incomplete one as the next action', () => {
    const progress = projectOnboarding(
      { ...EMPTY, hasApplication: true, hasPublishedPolicy: true },
      'owner',
    );
    expect(progress.completed).toBe(3);
    expect(progress.total).toBe(6);
    expect(progress.nextStep).toBe('key');
    expect(progress.steps[0]?.done).toBe(true);
  });

  it('attributes an action to an operator when the role cannot perform it', () => {
    const progress = projectOnboarding(EMPTY, 'viewer');
    const application = progress.steps.find((step) => step.id === 'application');
    expect(application?.operatorAction).toBe(true);
    expect(application?.action).toContain('admin');
    // A viewer with only the workspace step done has exactly one completed step,
    // so the checklist is still resumable.
    expect(progress.canResume).toBe(true);
  });

  it('marks a fully complete checklist as no longer resumable', () => {
    const progress = projectOnboarding(
      {
        hasWorkspace: true,
        hasApplication: true,
        hasPublishedPolicy: true,
        hasApiKey: true,
        hasRequested: true,
        hasProviderConnection: true,
      },
      'owner',
    );
    expect(progress.completed).toBe(progress.total);
    expect(progress.nextStep).toBeNull();
    expect(progress.canResume).toBe(false);
  });

  it('labels the provider connection as the reason live inference is not ready', () => {
    const progress = projectOnboarding(EMPTY, 'owner');
    const connection = progress.steps.find((step) => step.id === 'connection');
    expect(connection?.action).toContain('not ready');
  });
});
