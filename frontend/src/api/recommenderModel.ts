import { useState } from 'react';
import { useHasRole } from '../auth/useRoles';
import type { ModelCatalogEntry } from '../types/api';
import { useAdminSettings } from './admin';
import { useModels } from './paperTrading';

export interface RecommenderModelChoice {
  /** The model to show and to send; undefined until the catalog is loaded. */
  readonly model: string | undefined;
  readonly options: readonly ModelCatalogEntry[];
  readonly choose: (model: string) => void;
}

/**
 * The model of a recommendation run: the user's choice, else the recommender model set in
 * Admin, else (when that one is retired) the first model that can still be used.
 */
export function useRecommenderModelChoice(): RecommenderModelChoice {
  const [chosen, setChosen] = useState<string | null>(null);
  const settings = useAdminSettings(useHasRole('admin'));
  const { data: models } = useModels();

  const isLoaded = Array.isArray(models) && !settings.isLoading;
  const options = isLoaded ? models.filter((entry) => !entry.retired) : [];
  const preferred = chosen ?? settings.data?.recommender_model;
  const model = (options.find((entry) => entry.id === preferred) ?? options[0])?.id;

  return { model, options, choose: setChosen };
}
