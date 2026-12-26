'use client';

import { setReaderChoice, type ReaderChoice } from '@/lib/reader-choice-api';
import { RadioCards } from './choices';
import { useSend } from './form-dialog';
import { useToast } from './toast';

/** The decision model that recognises what kind of work a request asks for. */
export function ReaderChoiceForm({
  workspace,
  saved,
  manages,
}: {
  workspace: string;
  saved: ReaderChoice;
  manages: boolean;
}) {
  const toast = useToast();
  const { send, pending, error } = useSend(setReaderChoice, { workspace }, (done) =>
    toast(done.message),
  );
  const standard = saved.default_model ?? 'none, so tasks are not read';
  const options = [
    { value: 'default', name: 'Server default', can: `Now: ${standard}.` },
    { value: 'off', name: 'Off', can: 'No request text is sent to a decision model.' },
    ...saved.models.map(({ model, input_usd_per_million: price }) => ({
      value: model,
      name: model,
      can: `$${price} per million input tokens, paid by this workspace.`,
    })),
    // Disabled, so a save without another pick does not send or replace it.
    ...(saved.available
      ? []
      : [
          {
            value: saved.choice,
            name: saved.choice,
            can: 'No longer allowed on this server.',
            disabled: true,
          },
        ]),
  ];
  const gone = saved.available ? null : (
    <p role="alert" className="hd-error">
      {saved.choice} is no longer allowed on this server, so tasks are not read. Choose again.
    </p>
  );
  if (!manages) {
    const now = options.find(({ value }) => value === saved.choice)?.name ?? saved.choice;
    return (
      <>
        {gone}
        <p>{now}. Only an owner or admin can change this.</p>
      </>
    );
  }
  return (
    <form onSubmit={send} className="grid gap-4">
      {gone}
      <RadioCards
        name="choice"
        legend="Which model reads what each request is for?"
        initial={saved.choice}
        options={options}
      />
      <div className="hd-save">
        {error ? (
          <p role="alert" className="hd-error">
            {error}
          </p>
        ) : null}
        <button type="submit" className="hd-btn hd-btn--main" disabled={pending}>
          {pending ? 'Saving…' : 'Save'}
        </button>
      </div>
    </form>
  );
}
