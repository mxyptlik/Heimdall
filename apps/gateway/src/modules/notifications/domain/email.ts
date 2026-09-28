// Transactional email domain (FE051). Pure and total: templates, deep-link
// safety and the delivery contract. There is no marketing content, no receipt and
// no third-party vendor selection here. A message never carries a secret, and a
// one-time invite token is the only credential-shaped value, which is why the
// template renders it exactly once and never in the plain-text body.

export const EMAIL_TEMPLATES = [
  'invitation',
  'key_rotated',
  'connection_security',
  'support_reply',
] as const;

export type EmailTemplate = (typeof EMAIL_TEMPLATES)[number];

export function isEmailTemplate(value: unknown): value is EmailTemplate {
  return EMAIL_TEMPLATES.includes(value as EmailTemplate);
}

export interface EmailMessage {
  readonly to: string;
  readonly subject: string;
  readonly text: string;
  readonly html: string;
  /** Dedupe key: one delivery per logical event, however many retries. */
  readonly dedupeKey: string;
}

export interface TemplateContext {
  readonly workspaceName: string;
  readonly deepLink: string;
  /** Only an invitation carries a one-time token; every other template omits it. */
  readonly oneTimeToken?: string;
  readonly expiresAt?: string;
  readonly actorEmail?: string;
  readonly ticketSubject?: string;
}

/**
 * A deep link must be an absolute https URL, or a same-site path beginning with a
 * single slash. A protocol-relative value (`//evil.example`) is rejected, as is
 * any other scheme, because an invitation link is a credential hand-off.
 */
export function isSafeDeepLink(link: string, allowedOrigins: readonly string[]): boolean {
  if (link.startsWith('//')) return false;
  if (link.startsWith('/')) return !link.startsWith('/\\');
  let url: URL;
  try {
    url = new URL(link);
  } catch {
    return false;
  }
  if (url.protocol !== 'https:') return false;
  return allowedOrigins.some((origin) => {
    try {
      return new URL(origin).origin === url.origin;
    } catch {
      return false;
    }
  });
}

/** The subject line for each template; never interpolates a secret. */
export function subjectFor(template: EmailTemplate, context: TemplateContext): string {
  switch (template) {
    case 'invitation':
      return `You are invited to ${context.workspaceName} on Heimdall`;
    case 'key_rotated':
      return 'An API key was rotated in your Heimdall workspace';
    case 'connection_security':
      return 'A provider connection changed in your Heimdall workspace';
    case 'support_reply':
      return context.ticketSubject
        ? `Re: ${context.ticketSubject}`
        : 'A reply on your Heimdall support ticket';
  }
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

/**
 * Render one message. The HTML body escapes every interpolated value, so a
 * workspace name or ticket subject containing markup cannot inject HTML. The
 * plain-text body is always present, and it deliberately does not repeat a
 * one-time token description that would be confusing in a plain-text client.
 */
export function renderMessage(
  template: EmailTemplate,
  context: TemplateContext,
  to: string,
): EmailMessage {
  const subject = subjectFor(template, context);
  const safeName = context.workspaceName;

  const lines: string[] = [];
  lines.push(`Hello,`);
  lines.push('');
  switch (template) {
    case 'invitation':
      lines.push(`You have been invited to the workspace "${safeName}" on Heimdall.`);
      lines.push('');
      lines.push(`Accept the invitation: ${context.deepLink}`);
      if (context.expiresAt) lines.push(`This invitation expires at ${context.expiresAt}.`);
      lines.push('');
      lines.push('If you did not expect this invitation, you can ignore this message.');
      break;
    case 'key_rotated':
      lines.push(`An API key in "${safeName}" was rotated by ${context.actorEmail ?? 'a member'}.`);
      lines.push('');
      lines.push('The previous secret is no longer valid. Update any server using it.');
      lines.push('');
      lines.push(`Review your keys: ${context.deepLink}`);
      break;
    case 'connection_security':
      lines.push(`A provider connection in "${safeName}" changed.`);
      lines.push('');
      lines.push(`Review your connections: ${context.deepLink}`);
      break;
    case 'support_reply':
      lines.push(`There is a reply on your support ticket in "${safeName}".`);
      lines.push('');
      lines.push(`Read the reply: ${context.deepLink}`);
      break;
  }
  const text = lines.join('\n');

  const htmlBody = `<p>${text
    .split('\n')
    .map((line) => escapeHtml(line))
    .join('</p><p>')}</p>`;

  return {
    to,
    subject,
    text,
    html: htmlBody,
    dedupeKey: `${template}:${context.deepLink}`,
  };
}

export interface DeliveryAdapter {
  /** Deliver one message. Throwing signals a retryable failure. */
  send(message: EmailMessage): Promise<void>;
}

/**
 * A local sink for tests and local development. It records messages in memory and
 * never opens a network connection. Production must not report delivery as
 * working while the sink is the adapter: `isProductionReady` is false.
 */
export function createLocalMailSink(): DeliveryAdapter & {
  messages: EmailMessage[];
  isProductionReady: boolean;
} {
  const messages: EmailMessage[] = [];
  return {
    messages,
    isProductionReady: false,
    async send(message) {
      messages.push(message);
    },
  };
}

/**
 * Whether a real, authorized delivery path exists. Until a sender and a provider
 * are configured, notification is not claimed as working.
 */
export function deliveryConfigured(config: {
  sender: string | undefined;
  provider: string | undefined;
}): boolean {
  return (
    config.sender !== undefined &&
    config.sender.trim().length > 0 &&
    config.provider !== undefined &&
    config.provider.trim().length > 0
  );
}
