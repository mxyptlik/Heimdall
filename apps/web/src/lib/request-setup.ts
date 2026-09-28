import { consoleApi } from './console-session';

export interface RequestSetup {
  applications: readonly {
    applicationId: string;
    name: string;
    profile: string;
    policyVersion: string | null;
    status: string;
  }[];
  policies: readonly { version: string; active: boolean }[];
  readiness: {
    status: string;
    inferenceReady: boolean;
    checkedAt: string;
    components: readonly {
      id: string;
      state: string;
      reasons: readonly string[];
      requiresOperatorAction: boolean;
    }[];
  } | null;
  errors: readonly string[];
}

/** Read existing workspace projections concurrently. Missing data remains unknown. */
export async function loadRequestSetup({
  workspaceId,
  cookieHeader,
}: {
  workspaceId: string;
  cookieHeader: string;
}): Promise<{ ok: true; value: RequestSetup }> {
  const base = `/console/v1/workspaces/${encodeURIComponent(workspaceId)}`;
  const [apps, policies, readiness] = await Promise.all([
    consoleApi<{ applications: RequestSetup['applications'] }>(`${base}/applications`, {
      cookieHeader,
    }),
    consoleApi<{ versions: RequestSetup['policies'] }>(`${base}/policies`, { cookieHeader }),
    consoleApi<NonNullable<RequestSetup['readiness']>>(`${base}/readiness`, { cookieHeader }),
  ]);
  return {
    ok: true,
    value: {
      applications: apps.ok ? apps.value.applications : [],
      policies: policies.ok ? policies.value.versions : [],
      readiness: readiness.ok ? readiness.value : null,
      errors: [
        !apps.ok ? `Applications: ${apps.message}` : null,
        !policies.ok ? `Policies: ${policies.message}` : null,
        !readiness.ok ? `Readiness: ${readiness.message}` : null,
      ].filter((message): message is string => message !== null),
    },
  };
}
