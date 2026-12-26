'use server';

import { revalidatePath } from 'next/cache';
import type { ActionState } from './action-state';
import { api, type Result } from './workspace-api';

/** Whether a sample of this workspace's answers is judged, and by whom. */
export interface JudgeChoice {
  /** False when this server has no judge. */
  readonly available: boolean;
  readonly on: boolean;
  readonly model: string | null;
  readonly host: string | null;
  /** The share of eligible requests that is judged, from 0 to 1. */
  readonly sample: number | null;
}

function path(workspace: string): string {
  return `/v1/workspaces/${encodeURIComponent(workspace)}/routing/judge`;
}

export async function judgeChoice(workspace: string): Promise<Result<JudgeChoice>> {
  return api<JudgeChoice>(path(workspace));
}

export async function setJudge(_: ActionState | null, form: FormData): Promise<ActionState> {
  const workspace = String(form.get('workspace') ?? '');
  const on = form.get('on') === 'true';
  const shown = on
    ? { model: String(form.get('model') ?? ''), host: String(form.get('host') ?? '') }
    : {};
  const result = await api(path(workspace), 'PUT', { on, ...shown });
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/workspaces', 'layout');
  return { ok: true, message: on ? 'Judging is on.' : 'Judging is off.' };
}
