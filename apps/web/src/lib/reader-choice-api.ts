'use server';

import { revalidatePath } from 'next/cache';
import type { ActionState } from './action-state';
import { api, type Result } from './workspace-api';

/** Which decision model reads a workspace's tasks. */
export interface ReaderChoice {
  /** `default`, `off` or a model name. */
  readonly choice: string;
  readonly default_model: string | null;
  /** What the server allows besides its own setting. */
  readonly models: readonly { readonly model: string; readonly input_usd_per_million: string }[];
  /** False when the saved model is no longer allowed, so nothing is read. */
  readonly available: boolean;
}

function path(workspace: string): string {
  return `/v1/workspaces/${encodeURIComponent(workspace)}/routing/reader`;
}

export async function readerChoice(workspace: string): Promise<Result<ReaderChoice>> {
  return api<ReaderChoice>(path(workspace));
}

export async function setReaderChoice(_: ActionState | null, form: FormData): Promise<ActionState> {
  const workspace = String(form.get('workspace') ?? '');
  const choice = String(form.get('choice') ?? '');
  if (!choice) return { ok: false, message: 'Choose a decision model, or Off, first.' };
  const result = await api(path(workspace), 'PUT', { choice });
  if (!result.ok) return { ok: false, message: result.message };
  revalidatePath('/workspaces', 'layout');
  return { ok: true, message: 'Saved.' };
}
