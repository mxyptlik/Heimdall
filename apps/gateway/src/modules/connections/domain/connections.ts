// Connection domain (FE070): authenticated encryption for write-only secrets and
// endpoint validation.
//
// The secret store wraps plaintext with AES-256-GCM under a configured key. The
// ciphertext, nonce, tag and wrapping-key id are the only things persisted; a
// plaintext secret never reaches the database, a log, an error message, an export
// or a cache. `keyId` is a configuration label (not a secret) so the wrapping key
// can be rotated later without rewriting every row at once.
import {
  createCipheriv,
  createDecipheriv,
  createHash,
  randomBytes,
  timingSafeEqual,
} from 'node:crypto';

export interface WrappedSecret {
  readonly keyId: string;
  readonly nonce: string;
  readonly ciphertext: string;
  readonly authTag: string;
}

export interface SecretStore {
  readonly keyId: string;
  wrap(plaintext: string): WrappedSecret;
  unwrap(wrapped: WrappedSecret): string;
}

/**
 * Derive a 32-byte key from configured material. The material itself is never
 * stored; only its digest is used to derive the key, so a copy of the database
 * cannot reveal it.
 */
function deriveKey(material: string): Buffer {
  return createHash('sha256').update(material, 'utf8').digest();
}

export function createSecretStore(config: { keyId: string; material: string }): SecretStore {
  if (config.material.trim().length < 16) {
    // A blank or trivially short wrapping material must never be accepted: an
    // empty key would silently emasculate encryption. Creating the store is a
    // startup-time error instead.
    throw new Error(
      'connection secret wrapping material is missing or too short (set HEIMDALL_CONNECTION_SECRET_MATERIAL)',
    );
  }
  const key = deriveKey(config.material);
  return {
    keyId: config.keyId,
    wrap(plaintext) {
      const nonce = randomBytes(12);
      const cipher = createCipheriv('aes-256-gcm', key, nonce);
      const ciphertext = Buffer.concat([cipher.update(plaintext, 'utf8'), cipher.final()]);
      return {
        keyId: config.keyId,
        nonce: nonce.toString('base64'),
        ciphertext: ciphertext.toString('base64'),
        authTag: cipher.getAuthTag().toString('base64'),
      };
    },
    unwrap(wrapped) {
      if (wrapped.keyId !== config.keyId) {
        // A different wrapping key must be an explicit rotation step, not a
        // silent misread.
        throw new Error(`wrapped secret uses key ${wrapped.keyId}, not ${config.keyId}`);
      }
      const decipher = createDecipheriv('aes-256-gcm', key, Buffer.from(wrapped.nonce, 'base64'));
      decipher.setAuthTag(Buffer.from(wrapped.authTag, 'base64'));
      return Buffer.concat([
        decipher.update(Buffer.from(wrapped.ciphertext, 'base64')),
        decipher.final(),
      ]).toString('utf8');
    },
  };
}

/** Redact any configured key material out of an arbitrary string (defence in depth). */
export function redactSecret(text: string, secret: string): string {
  if (secret.length === 0) return text;
  return text.split(secret).join('[redacted]');
}

/**
 * SSRF validation for a custom endpoint (FE070). A hosted connection may not
 * target loopback, private, link-local or cloud-metadata addresses, and a
 * non-HTTPS endpoint is refused unless the operator explicitly allows a private
 * network for a self-host connection.
 */
export interface EndpointVerdict {
  readonly allowed: boolean;
  readonly reason: string;
}

const BLOCKED_HOSTS = new Set(['localhost', 'metadata.google.internal', '169.254.169.254']);

export function validateEndpoint(
  rawUrl: string,
  options: { allowPrivateNetwork: boolean },
): EndpointVerdict {
  let url: URL;
  try {
    url = new URL(rawUrl);
  } catch {
    return { allowed: false, reason: 'endpoint is not a valid URL' };
  }
  if (url.protocol !== 'https:' && !(options.allowPrivateNetwork && url.protocol === 'http:')) {
    return {
      allowed: false,
      reason:
        'endpoint must use https (http is allowed only for an explicit private-network self-host connection)',
    };
  }
  const host = url.hostname.toLowerCase();
  if (BLOCKED_HOSTS.has(host)) {
    return { allowed: false, reason: 'endpoint targets a blocked host' };
  }
  const isIpv4 = /^\d{1,3}(\.\d{1,3}){3}$/.test(host);
  const isIpv6 = host.includes(':');
  if (!options.allowPrivateNetwork) {
    if (isIpv4) {
      const [a, b] = host.split('.').map((n) => Number(n));
      const isLoopback = a === 127;
      const isPrivate =
        a === 10 ||
        (a === 172 && typeof b === 'number' && b >= 16 && b <= 31) ||
        (a === 192 && b === 168);
      const isLinkLocal = a === 169 && b === 254;
      if (isLoopback || isPrivate || isLinkLocal) {
        return {
          allowed: false,
          reason: 'endpoint resolves to a private, loopback or link-local address',
        };
      }
    }
    if (
      isIpv6 &&
      (host === '::1' || host.startsWith('fc') || host.startsWith('fd') || host.startsWith('fe80'))
    ) {
      return {
        allowed: false,
        reason: 'endpoint resolves to a private or link-local IPv6 address',
      };
    }
    if (host.endsWith('.local') || host.endsWith('.internal')) {
      return { allowed: false, reason: 'endpoint targets an internal-only hostname' };
    }
  }
  return { allowed: true, reason: 'ok' };
}

export function constantTimeEquals(a: string, b: string): boolean {
  const left = Buffer.from(a, 'utf8');
  const right = Buffer.from(b, 'utf8');
  return left.length === right.length && timingSafeEqual(left, right);
}
