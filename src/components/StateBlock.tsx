import type { ReactNode } from 'react';
import { AlertTriangle, Loader2, Inbox } from 'lucide-react';

interface StateBlockProps {
  kind: 'loading' | 'error' | 'empty';
  title: string;
  detail?: ReactNode;
  action?: ReactNode;
}

/**
 * Loading, error and empty states. Empty means empty: the Atlas never renders
 * placeholder or sample events to fill a panel.
 */
export default function StateBlock({ kind, title, detail, action }: StateBlockProps) {
  const Icon = kind === 'loading' ? Loader2 : kind === 'error' ? AlertTriangle : Inbox;
  return (
    <div
      className={`state state--${kind}`}
      role={kind === 'error' ? 'alert' : 'status'}
      aria-live={kind === 'error' ? 'assertive' : 'polite'}
    >
      <Icon size={20} aria-hidden="true" className={kind === 'loading' ? 'spin' : undefined} />
      <div>
        <p className="state__title">{title}</p>
        {detail ? <p className="state__detail">{detail}</p> : null}
        {action ? <div className="state__action">{action}</div> : null}
      </div>
    </div>
  );
}
