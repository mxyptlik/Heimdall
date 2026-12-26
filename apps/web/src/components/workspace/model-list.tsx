'use client';

import { useContext, useEffect, useId, useRef, useState } from 'react';
import type { Model, ModelPage } from '@/lib/workspace-api';
import { price } from '@/lib/workspace-words';
import { ModelLabels } from './model-labels';
import { FormState } from './save-hold';

const CAN = { free: 'Free', tools: 'Uses tools', images: 'Reads images', files: 'Reads files' };
type Can = keyof typeof CAN;
export const MOST_PICKED = 200;
/** The most the list gives in one reply. */
const MOST_A_PAGE = 100;
/** How long "Select all shown" may take before it gives up, in milliseconds. */
const PICK_WAIT = 15_000;
/** How close to the end of the list, in pixels, the next page is fetched. */
const NEAR_END = 200;

async function readPage(query: URLSearchParams, signal?: AbortSignal): Promise<ModelPage> {
  const reply = await fetch(`/v1/catalog?${query}`, signal ? { signal } : {});
  if (!reply.ok) throw new Error(String(reply.status));
  return (await reply.json()) as ModelPage;
}

/** The models only this workspace's own connections offer. The public list never has them. */
async function readOwn(
  workspace: string,
  query: URLSearchParams,
  signal?: AbortSignal,
): Promise<readonly Model[]> {
  const url = `/v1/workspaces/${encodeURIComponent(workspace)}/models?${query}`;
  const reply = await fetch(url, signal ? { signal } : {});
  if (reply.status === 404) return []; // An older server has no such list.
  if (!reply.ok) throw new Error(String(reply.status));
  return ((await reply.json()) as { models: readonly Model[] }).models;
}

/**
 * The models Heimdall supports, 50 at a time, with search. With `picked` it is a checklist,
 * and `onPickAll` gets the id of every model that matches the search and filters.
 * With `workspace` it also shows, first, what only that workspace's connections offer.
 */
export function ModelList({
  picked,
  onPick,
  onPickAll,
  label,
  tall = false,
  workspace,
}: {
  picked?: readonly string[];
  onPick?: (id: string, on: boolean) => void;
  onPickAll?: ((ids: readonly string[]) => void) | undefined;
  /** Which list this is, to tell two "Select all shown" buttons apart. */
  label?: string;
  tall?: boolean;
  workspace?: string | undefined;
}) {
  const id = useId();
  const [search, setSearch] = useState('');
  const [can, setCan] = useState<readonly Can[]>([]);
  const [sort, setSort] = useState('newest');
  const [models, setModels] = useState<readonly Model[]>([]);
  const [own, setOwn] = useState<readonly Model[]>([]);
  const [found, setFound] = useState<{ total: number; next: number | null } | null>(null);
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [again, setAgain] = useState(0);
  const [picking, setPicking] = useState(false);
  const [note, setNote] = useState('');
  const chosen = useRef(picked);
  chosen.current = picked;
  const running = useRef<AbortController | null>(null);
  const before = useRef(picked);
  const { hold } = useContext(FormState);

  /** Drop a "Select all shown" still loading, and whatever it last said. */
  function cancel() {
    running.current?.abort();
    running.current = null;
    setPicking(false);
    setNote('');
  }

  useEffect(() => (picking ? hold() : undefined), [picking, hold]);

  // Something was unticked or removed, so a selection asked for earlier must not arrive.
  useEffect(() => {
    if (before.current?.some((each) => !picked?.includes(each))) cancel();
    before.current = picked;
  }, [picked]);

  // The search, filters or sort changed, or the list is going away.
  useEffect(() => cancel, [search, can, sort]);

  const query = (offset: number) => {
    const params = new URLSearchParams({ search, sort, offset: String(offset) });
    can.forEach((each) => params.append('can', each));
    return params;
  };

  useEffect(() => {
    const stop = new AbortController();
    setState('loading');
    // Wait for a pause in the typing.
    const timer = setTimeout(async () => {
      try {
        const [page, mine] = await Promise.all([
          readPage(query(0), stop.signal),
          workspace ? readOwn(workspace, query(0), stop.signal) : [],
        ]);
        setOwn(mine);
        setModels(page.models);
        setFound(page);
        setState('ready');
      } catch {
        if (!stop.signal.aborted) setState('failed');
      }
    }, 200);
    return () => {
      clearTimeout(timer);
      stop.abort();
    };
    // `query` is made from these.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search, can, sort, again, workspace]);

  async function more() {
    if (state !== 'ready' || !found || found.next === null) return;
    const asked = query(found.next).toString();
    setState('loading');
    try {
      const page = await readPage(new URLSearchParams(asked));
      setModels((before) => {
        const known = new Set(before.map((each) => each.id));
        return [...before, ...page.models.filter((each) => !known.has(each.id))];
      });
      setFound(page);
      setState('ready');
    } catch {
      setState('failed');
    }
  }

  /** Tick every match, including those on pages not fetched yet. All of them or none. */
  async function pickAll() {
    if (!found) return;
    const full = `A list holds at most ${MOST_PICKED} models. Narrow the search or filters first.`;
    setNote('');
    const stop = new AbortController();
    running.current = stop;
    let late = false;
    const timer = setTimeout(() => {
      late = true;
      stop.abort();
    }, PICK_WAIT);
    setPicking(true);
    try {
      const ids: string[] = own.filter((each) => !each.pending).map((each) => each.id);
      // Models still pending are not ticked, so they do not count toward the most.
      const tooMany = () => new Set([...(chosen.current ?? []), ...ids]).size > MOST_PICKED;
      for (let offset: number | null = 0; offset !== null; ) {
        const params = query(offset);
        params.set('limit', String(MOST_A_PAGE));
        const page: ModelPage = await readPage(params, stop.signal);
        stop.signal.throwIfAborted();
        ids.push(...page.models.filter((each) => !each.pending).map((each) => each.id));
        offset = tooMany() ? null : page.next;
      }
      if (tooMany()) setNote(full);
      else onPickAll?.(ids);
    } catch {
      if (late || !stop.signal.aborted) {
        setNote('Not all models could be loaded, so none were ticked. Try again.');
      }
    } finally {
      clearTimeout(timer);
      if (running.current === stop) {
        running.current = null;
        setPicking(false);
      }
    }
  }

  const mine = new Set(own.map((each) => each.id));
  const rows = [...own, ...models.filter((each) => !mine.has(each.id))];
  const total = found ? found.total + own.length : 0;

  return (
    <div className="hd-models">
      <div className="hd-models-top">
        <div className="hd-field">
          <label htmlFor={`${id}-search`}>Search models</label>
          <input
            id={`${id}-search`}
            type="search"
            autoComplete="off"
            placeholder="Claude, GPT, Gemini…"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') event.preventDefault(); // It would send the whole form.
            }}
          />
        </div>
        <div className="hd-field">
          <label htmlFor={`${id}-sort`}>Show first</label>
          <select id={`${id}-sort`} value={sort} onChange={(event) => setSort(event.target.value)}>
            <option value="newest">Newest</option>
            <option value="cheapest">Cheapest</option>
            <option value="name">A to Z</option>
          </select>
        </div>
      </div>
      <div className="hd-chips" role="group" aria-label="Only show models that">
        {(Object.keys(CAN) as Can[]).map((each) => (
          <label key={each} className="hd-chip">
            <input
              type="checkbox"
              aria-label={CAN[each]}
              checked={can.includes(each)}
              onChange={(event) =>
                setCan(event.target.checked ? [...can, each] : can.filter((one) => one !== each))
              }
            />
            <span>{CAN[each]}</span>
          </label>
        ))}
      </div>
      <p role="status" className="hd-hint">
        {state === 'failed'
          ? 'The list could not be loaded.'
          : found
            ? `${total} ${total === 1 ? 'model' : 'models'}. Prices are for a million tokens, about 750,000 words.`
            : 'Loading models…'}
      </p>
      {onPickAll ? (
        <div>
          <button
            type="button"
            className="hd-btn hd-btn--quiet"
            aria-label={label ? `Select all shown: ${label}` : undefined}
            disabled={state !== 'ready' || picking || !total}
            onClick={() => void pickAll()}
          >
            {picking ? 'Selecting…' : 'Select all shown'}
          </button>
          {note ? (
            <p role="alert" className="hd-error">
              {note}
            </p>
          ) : null}
        </div>
      ) : null}
      {state === 'failed' ? (
        <button type="button" className="hd-btn hd-btn--quiet" onClick={() => setAgain(again + 1)}>
          Try again
        </button>
      ) : null}
      <ul
        className={`hd-model-rows ${tall ? 'hd-model-rows--tall' : ''}`}
        aria-label="Models"
        tabIndex={0}
        aria-busy={state === 'loading'}
        onScroll={(event) => {
          const box = event.currentTarget;
          if (box.scrollHeight - box.scrollTop - box.clientHeight < NEAR_END) void more();
        }}
      >
        {rows.map((model) => {
          const about = (
            <>
              <span className="min-w-0 flex-1">
                <strong>{model.name}</strong>
                <ModelLabels model={model} />
                <small>{model.id}</small>
                {mine.has(model.id) ? <small>Only on your connections</small> : null}
              </span>
              {model.input_usd_per_million === null ||
              model.output_usd_per_million === null ? null : (
                <span className="hd-price">
                  {price(model.input_usd_per_million, model.output_usd_per_million)}
                </span>
              )}
            </>
          );
          return (
            <li key={model.id}>
              {picked ? (
                <label className="hd-model">
                  <input
                    type="checkbox"
                    aria-label={model.name}
                    checked={picked.includes(model.id)}
                    disabled={
                      !picked.includes(model.id) && (model.pending || picked.length >= MOST_PICKED)
                    }
                    onChange={(event) => onPick?.(model.id, event.target.checked)}
                  />
                  {about}
                </label>
              ) : (
                <div className="hd-model">{about}</div>
              )}
            </li>
          );
        })}
        {found && found.next !== null ? (
          <li>
            <button
              type="button"
              className="hd-btn hd-btn--link"
              disabled={state === 'loading'}
              onClick={() => void more()}
            >
              {state === 'loading' ? 'Loading…' : 'Show more'}
            </button>
          </li>
        ) : null}
      </ul>
      {found && total === 0 && state === 'ready' ? (
        <p>No model matches. Try a shorter name or fewer filters.</p>
      ) : null}
    </div>
  );
}

/** Pick models from the list. What is picked is sent as `name`, one on each line. */
export function ModelPicker({
  name,
  label,
  initial,
  workspace,
  gone = [],
  goneText = 'No longer available',
  single = false,
}: {
  name: string;
  label: string;
  initial: readonly string[];
  workspace?: string;
  /** Saved names that can no longer be served. They stay until removed. */
  gone?: readonly string[];
  goneText?: string;
  /** One model at most: ticking another takes its place. */
  single?: boolean;
}) {
  const [picked, setPicked] = useState(initial);
  const { changed } = useContext(FormState);
  return (
    <div className="grid gap-3">
      <input type="hidden" name={name} value={picked.join('\n')} />
      <div>
        <p className="mb-2 font-semibold" aria-live="polite" aria-atomic="true">
          {label} <span className="hd-hint">({picked.length} chosen)</span>
        </p>
        {picked.length === 0 ? null : (
          <ul className="hd-picked" aria-label={label}>
            {picked.map((id) => (
              <li key={id}>
                {id}
                {gone.includes(id) ? <small> {goneText}</small> : null}
                <button
                  type="button"
                  aria-label={`Remove ${id}`}
                  onClick={() => {
                    setPicked(picked.filter((each) => each !== id));
                    changed();
                  }}
                >
                  ×
                </button>
              </li>
            ))}
            {picked.length > 1 ? (
              <li className="hd-picked-clear">
                <button
                  type="button"
                  onClick={() => {
                    setPicked([]);
                    changed();
                  }}
                >
                  Clear all
                </button>
              </li>
            ) : null}
          </ul>
        )}
      </div>
      <ModelList
        workspace={workspace}
        picked={picked}
        label={label}
        onPick={(id, on) =>
          setPicked((before) =>
            on ? [...(single ? [] : before), id] : before.filter((each) => each !== id),
          )
        }
        onPickAll={
          single
            ? undefined
            : (ids) => {
                setPicked((before) => [...new Set([...before, ...ids])]);
                if (ids.some((id) => !picked.includes(id))) changed();
              }
        }
      />
    </div>
  );
}
