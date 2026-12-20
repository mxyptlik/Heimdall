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
  // The WHATWG URL parser serializes an IPv6 host WITH brackets, so `new URL(
  // 'https://[::1]/').hostname` is `[::1]` and every bare comparison against `::1`
  // silently fails. Strip them before matching.
  const bareHost = host.startsWith('[') && host.endsWith(']') ? host.slice(1, -1) : host;
  const isIpv6 = bareHost.includes(':');
  if (!options.allowPrivateNetwork) {
    if (isIpv4 && isBlockedIpv4(host)) {
      return {
        allowed: false,
        reason: 'endpoint resolves to a private, loopback or link-local address',
      };
    }
    if (isIpv6 && isBlockedIpv6(bareHost)) {
      return {
        allowed: false,
        reason: 'endpoint resolves to a private, loopback or link-local IPv6 address',
      };
    }
    if (bareHost.endsWith('.local') || bareHost.endsWith('.internal')) {
      return { allowed: false, reason: 'endpoint targets an internal-only hostname' };
    }
  }
  return { allowed: true, reason: 'ok' };
}

/**
 * Whether an unbracketed, lowercased IPv6 literal is loopback, unspecified,
 * unique-local, link-local, or an IPv4-mapped/embedded form of one of those.
 *
 * IPv4-mapped addresses matter because `::ffff:127.0.0.1` and `::ffff:7f00:1` are
 * both loopback, and a check that only understood the dotted form would let the
 * hexadecimal form through.
 */
function isBlockedIpv6(address: string): boolean {
  const value = address.toLowerCase();

  if (value === '::1' || value === '::') return true;
  // fc00::/7 unique-local.
  if (/^f[cd]/.test(value)) return true;
  // fe80::/10 link-local.
  if (/^fe[89ab]/.test(value)) return true;

  // IPv4-mapped (::ffff:a.b.c.d) and IPv4-compatible (::a.b.c.d): delegate to the
  // IPv4 rules for the trailing dotted quad.
  const dotted = value.match(/:(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})$/);
  if (dotted) return isBlockedIpv4(dotted[1] as string);

  // IPv4-mapped written with hexadecimal pairs, e.g. ::ffff:7f00:1.
  const hexMapped = value.match(/^::ffff:([0-9a-f]{1,4}):([0-9a-f]{1,4})$/);
  if (hexMapped) {
    const high = Number.parseInt(hexMapped[1] as string, 16);
    const low = Number.parseInt(hexMapped[2] as string, 16);
    return isBlockedIpv4(`${high >> 8}.${high & 0xff}.${low >> 8}.${low & 0xff}`);
  }

  return false;
}

/** The IPv4 rules, reused for IPv4-mapped IPv6 literals. */
function isBlockedIpv4(address: string): boolean {
  const [a, b] = address.split('.').map((part) => Number(part));
  if (a === 127) return true;
  if (a === 10) return true;
  if (a === 172 && typeof b === 'number' && b >= 16 && b <= 31) return true;
  if (a === 192 && b === 168) return true;
  if (a === 169 && b === 254) return true;
  // 0.0.0.0/8 and the unspecified address resolve to the local host.
  if (a === 0) return true;
  return false;
}

export function constantTimeEquals(a: string, b: string): boolean {
  const left = Buffer.from(a, 'utf8');
  const right = Buffer.from(b, 'utf8');
  return left.length === right.length && timingSafeEqual(left, right);
}
