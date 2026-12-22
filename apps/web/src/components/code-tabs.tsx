'use client';

import { useState } from 'react';
import { Tabs } from '@heimdall/ui';
import { CodeBlock } from './code-block';

export function CodeTabs({
  samples,
}: {
  samples: readonly { id: string; label: string; language: string; code: string }[];
}) {
  const [active, setActive] = useState(samples[0]?.id ?? '');
  return (
    <Tabs
      activeId={active}
      onChange={setActive}
      items={samples.map((sample) => ({
        id: sample.id,
        label: sample.label,
        panel: <CodeBlock language={sample.language} code={sample.code} />,
      }))}
    />
  );
}
