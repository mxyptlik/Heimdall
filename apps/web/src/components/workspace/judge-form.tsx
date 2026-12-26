'use client';

import { setJudge, type JudgeChoice } from '@/lib/judge-api';
import { useSend } from './form-dialog';
import { useToast } from './toast';

/** Turning the judge of finished answers on or off, with what that sends and to whom. */
export function JudgeForm({
  workspace,
  saved,
  manages,
}: {
  workspace: string;
  saved: JudgeChoice;
  manages: boolean;
}) {
  const toast = useToast();
  const { send, pending, error } = useSend(setJudge, { workspace }, (done) => toast(done.message));
  const share = `${Math.round((saved.sample ?? 0) * 1000) / 10}%`;
  return (
    <div className="grid justify-items-start gap-3">
      <p>
        A second model can check whether finished answers did what was asked. Its verdicts are only
        counted in this workspace’s evidence report. They do not change which model is picked. The
        person who runs this server pays for it.
      </p>
      <p>
        When it is on, for about {share} of requests that use <code>auto</code>, the latest message,
        a short part of the conversation before it and the final answer are sent through OpenRouter
        to <strong>{saved.model}</strong>, run by <strong>{saved.host}</strong> and by no other
        host. The host is told not to collect the data.
      </p>
      <p>
        Keys, tokens and passwords that are easy to spot are removed first. The filter may miss
        some. The text may contain other people’s personal data. Heimdall does not store it.
      </p>
      <p>Judging is {saved.on ? 'on' : 'off'}.</p>
      {manages ? (
        <form onSubmit={send} className="grid justify-items-start gap-3">
          <input type="hidden" name="on" value={saved.on ? 'false' : 'true'} />
          <input type="hidden" name="model" value={saved.model ?? ''} />
          <input type="hidden" name="host" value={saved.host ?? ''} />
          {error ? (
            <p role="alert" className="hd-error">
              {error}
            </p>
          ) : null}
          <button type="submit" className="hd-btn hd-btn--main" disabled={pending}>
            {pending ? 'Saving…' : saved.on ? 'Turn off' : 'Turn on'}
          </button>
        </form>
      ) : (
        <p>Only an owner or admin can change this.</p>
      )}
    </div>
  );
}
