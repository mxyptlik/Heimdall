'use client';

import { useId, useState } from 'react';
import type { ModelMaker, ModelPolicy, ModelTreeEntry } from '@/lib/connection-controls';
import {
  DEFAULT_MODEL_POLICY,
  MODEL_MODES,
  READ_ONLY_NOTE,
  buildModelTree,
  checkState,
  summarizeModelPolicy,
  validateModelPolicy,
} from '@/lib/connection-controls';
import { ModelLabels } from './model-labels';
import { TriCheckbox } from './tri-checkbox';

export interface ModelTreeProps {
  models: readonly ModelTreeEntry[];
  value?: ModelPolicy;
  defaultValue?: ModelPolicy;
  onChange?: (policy: ModelPolicy) => void;
  searchable?: boolean;
  readOnly?: boolean;
  disabled?: boolean;
}

function matches(model: ModelTreeEntry, query: string): boolean {
  if (!query) return true;
  return [model.name, model.id, model.maker, model.family].some((field) =>
    field.toLowerCase().includes(query),
  );
}

function visibleTreeOf(tree: readonly ModelMaker[], query: string): readonly ModelMaker[] {
  return tree
    .map((maker) => ({
      ...maker,
      families: maker.families
        .map((family) => ({
          ...family,
          models: family.models.filter((model) => matches(model, query)),
        }))
        .filter((family) => family.models.length > 0),
    }))
    .filter((maker) => maker.families.length > 0);
}

export function ModelTree({
  models,
  value,
  defaultValue,
  onChange,
  searchable = true,
  readOnly = false,
  disabled = false,
}: ModelTreeProps) {
  const id = useId();
  const [inner, setInner] = useState<ModelPolicy>(() => defaultValue ?? DEFAULT_MODEL_POLICY);
  const [search, setSearch] = useState('');
  const policy = value ?? inner;
  const locked = readOnly || disabled;
  const tree = buildModelTree(models);
  const visibleTree = visibleTreeOf(tree, search.trim().toLowerCase());
  const errors = validateModelPolicy(policy, models);
  const shown = visibleTree.flatMap((maker) =>
    maker.families.flatMap((family) => family.models.map((model) => model.id)),
  );

  function change(next: ModelPolicy) {
    if (locked) return;
    if (value === undefined) setInner(next);
    onChange?.(next);
  }

  function toggleModels(ids: readonly string[], on: boolean) {
    const next = new Set(policy.models);
    for (const modelId of ids) {
      if (on) next.add(modelId);
      else next.delete(modelId);
    }
    const known = models.filter((model) => next.has(model.id)).map((model) => model.id);
    const unknown = policy.models.filter(
      (modelId) => next.has(modelId) && !models.some((model) => model.id === modelId),
    );
    change({ ...policy, models: [...known, ...unknown] });
  }

  return (
    <section className="grid gap-4" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>Models</h2>
      {readOnly ? <p className="hd-hint">{READ_ONLY_NOTE}</p> : null}
      <fieldset className="hd-set">
        <legend>Which models may Heimdall use?</legend>
        <div className="hd-cards">
          {MODEL_MODES.map((option) => (
            <label key={option.value} className="hd-card" htmlFor={`${id}-mode-${option.value}`}>
              <input
                id={`${id}-mode-${option.value}`}
                type="radio"
                name={`${id}-model-mode`}
                value={option.value}
                aria-label={option.name}
                aria-describedby={`${id}-mode-${option.value}-can`}
                checked={policy.model_mode === option.value}
                disabled={locked}
                onChange={() => change({ ...policy, model_mode: option.value })}
                className="mt-1.5 shrink-0"
              />
              <span>
                <strong>{option.name}</strong>
                <small id={`${id}-mode-${option.value}-can`}>{option.can}</small>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <p role="status" className="hd-hint">
        {summarizeModelPolicy(policy, models)}
      </p>

      {errors.length > 0 ? (
        <div className="grid gap-1">
          {errors.map((error) => (
            <p key={error} role="alert" className="hd-error">
              {error}
            </p>
          ))}
        </div>
      ) : null}

      {policy.model_mode === 'only' || policy.model_mode === 'set' ? (
        models.length === 0 ? (
          <p className="hd-hint">No models are available yet.</p>
        ) : (
          <div className="grid gap-3">
            {searchable ? (
              <div className="hd-field">
                <label htmlFor={`${id}-search`}>Search models</label>
                <input
                  id={`${id}-search`}
                  type="search"
                  autoComplete="off"
                  placeholder="Claude, GPT, Gemini…"
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  disabled={locked}
                />
              </div>
            ) : null}
            <div>
              <button
                type="button"
                className="hd-btn hd-btn--quiet"
                disabled={locked || shown.length === 0}
                onClick={() => toggleModels(shown, true)}
              >
                Select all shown
              </button>
            </div>
            <div role="group" aria-label="Model tree" className="grid gap-3">
              {visibleTree.length === 0 ? <p className="hd-hint">No model matches.</p> : null}
              {visibleTree.map((maker) => {
                const fullMaker = tree.find((each) => each.id === maker.id) ?? maker;
                return (
                  <div key={maker.id} className="grid gap-2">
                    <strong>{maker.name}</strong>
                    <ul className="m-0 grid list-none gap-2 pl-6">
                      {maker.families.map((family) => {
                        const fullFamily =
                          fullMaker.families.find((each) => each.id === family.id) ?? family;
                        const familyIds = fullFamily.models.map((model) => model.id);
                        return (
                          <li key={family.id} className="grid gap-2">
                            <TriCheckbox
                              id={`${id}-family-${family.id.replaceAll(/[^a-zA-Z0-9_-]/g, '_')}`}
                              label={family.name}
                              ariaLabel={`${family.name} family`}
                              state={checkState(familyIds, policy.models)}
                              disabled={locked}
                              onChange={(on) => toggleModels(familyIds, on)}
                            />
                            <ul className="m-0 grid list-none gap-1 pl-6">
                              {family.models.map((model) => (
                                <li key={model.id}>
                                  <TriCheckbox
                                    id={`${id}-model-${model.id.replaceAll(/[^a-zA-Z0-9_-]/g, '_')}`}
                                    label={
                                      <>
                                        {model.name}
                                        <ModelLabels model={model} />
                                      </>
                                    }
                                    ariaLabel={model.name}
                                    state={
                                      policy.models.includes(model.id) ? 'checked' : 'unchecked'
                                    }
                                    disabled={locked}
                                    onChange={(on) => toggleModels([model.id], on)}
                                  />
                                </li>
                              ))}
                            </ul>
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                );
              })}
            </div>
          </div>
        )
      ) : null}

      {policy.model_mode === 'one' ? (
        <div className="hd-field">
          <label htmlFor={`${id}-pin`}>Model to stick to</label>
          <select
            id={`${id}-pin`}
            value={policy.pinned_model ?? ''}
            disabled={locked}
            onChange={(event) => change({ ...policy, pinned_model: event.target.value || null })}
          >
            <option value="">Choose a model</option>
            {tree.map((maker) => (
              <optgroup key={maker.id} label={maker.name}>
                {maker.families
                  .flatMap((family) => family.models)
                  .map((model) => (
                    <option key={model.id} value={model.id}>
                      {model.name} ({model.id})
                    </option>
                  ))}
              </optgroup>
            ))}
          </select>
          <small>
            Every request uses this exact model. If it cannot serve the request, Heimdall stops
            instead of switching to another model.
          </small>
        </div>
      ) : null}
    </section>
  );
}
