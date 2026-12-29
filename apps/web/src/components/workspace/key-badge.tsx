import type { Key } from '@/lib/workspace-api';
import { KEY_STATUS } from '@/lib/workspace-words';

const DAY = 86_400_000;

/** Whether a key works, or how soon it will stop. */
export function KeyBadge({ current }: { current: Key }) {
  if (current.status === 'active' && current.expires_at) {
    const days = Math.ceil((Date.parse(current.expires_at) - Date.now()) / DAY);
    if (days <= 14) {
      const when = days <= 1 ? 'within a day' : `in ${days} days`;
      return <span className="hd-badge hd-badge--warn">Stops {when}</span>;
    }
  }
  const tone = { active: 'good', paused: 'warn', expired: 'bad', revoked: 'bad' }[current.status];
  const text = current.status === 'revoked' ? 'Deleted' : KEY_STATUS[current.status];
  return <span className={`hd-badge hd-badge--${tone}`}>{text}</span>;
}
