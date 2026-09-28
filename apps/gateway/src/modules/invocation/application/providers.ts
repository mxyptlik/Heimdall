// Provider wiring for the deployed process (FE026).
//
// The composition root previously supplied no completion provider, so the live
// invocation path could only fail. This module builds providers from validated
// configuration: an OpenRouter key covers hosted families, and native providers
// are added only when their own configuration is present. When nothing is
// configured the gateway still starts and refuses invocation with a clear
// PROVIDER_UNAVAILABLE rather than pretending a provider exists.
import type { CompletionProvider } from './coordinator.js';
import { createOpenRouterAdapter } from '../adapters/openrouter.js';

export interface ProviderConfig {
  /** OpenRouter key covering hosted families (BYOK by default). */
  readonly openrouterApiKey?: string | undefined;
  /** Optional native OpenAI key; absent means that adapter is not wired. */
  readonly openaiApiKey?: string | undefined;
  readonly openaiBaseUrl?: string | undefined;
  /** Optional native Anthropic key; absent means that adapter is not wired. */
  readonly anthropicApiKey?: string | undefined;
  /** Optional explicitly supported OpenAI-compatible endpoint. */
  readonly compatibleBaseUrl?: string | undefined;
  readonly compatibleApiKey?: string | undefined;
  readonly fetchImpl?: typeof fetch;
}

export interface ProviderWiring {
  readonly providers: Record<string, CompletionProvider>;
  /** Which provider ids were wired, for readiness reporting (no secrets). */
  readonly configured: readonly string[];
}

/**
 * Build the provider registry. Keys are never logged or returned; only the
 * provider ids appear in `configured`.
 */
export function buildProviders(config: ProviderConfig): ProviderWiring {
  const providers: Record<string, CompletionProvider> = {};
  const configured: string[] = [];

  if (config.openrouterApiKey !== undefined && config.openrouterApiKey.trim() !== '') {
    providers['openrouter'] = createOpenRouterAdapter({
      apiKey: config.openrouterApiKey,
      ...(config.fetchImpl === undefined ? {} : { fetchImpl: config.fetchImpl }),
    });
    configured.push('openrouter');
  }

  if (config.openaiApiKey !== undefined && config.openaiApiKey.trim() !== '') {
    // The native OpenAI adapter is the same wire protocol as the compatible
    // adapter pointed at the OpenAI endpoint; it is added as its own provider
    // id so attribution stays explicit.
    providers['openai'] = createOpenRouterAdapter({
      apiKey: config.openaiApiKey,
      baseUrl: config.openaiBaseUrl ?? 'https://api.openai.com/v1',
      ...(config.fetchImpl === undefined ? {} : { fetchImpl: config.fetchImpl }),
    });
    configured.push('openai');
  }

  if (
    config.compatibleBaseUrl !== undefined &&
    config.compatibleBaseUrl.trim() !== '' &&
    config.compatibleApiKey !== undefined
  ) {
    providers['openai-compatible'] = createOpenRouterAdapter({
      apiKey: config.compatibleApiKey,
      baseUrl: config.compatibleBaseUrl,
      ...(config.fetchImpl === undefined ? {} : { fetchImpl: config.fetchImpl }),
    });
    configured.push('openai-compatible');
  }

  return { providers, configured };
}
