const LABELS = [
  ['new', 'New', 'hd-badge--good', 'First seen at a provider in the last 14 days.'],
  ['estimated', 'Estimated', '', 'No test results yet: its standing is a guess from its family.'],
  [
    'pending',
    'Details pending',
    'hd-badge--warn',
    'Its price or a limit is unknown, so it cannot be used yet.',
  ],
] as const;

/** What a person should know about a model before picking it. */
export function ModelLabels({
  model,
}: {
  model: { readonly new?: boolean; readonly estimated?: boolean; readonly pending?: boolean };
}) {
  return (
    <>
      {LABELS.filter(([key]) => model[key]).map(([key, text, kind, why]) => (
        <span key={key} className={`hd-badge ${kind} ml-2`} title={why}>
          {text}
        </span>
      ))}
    </>
  );
}
