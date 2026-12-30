import { useParams } from 'react-router-dom';
import { useUniverseUpdate } from '../../api/universe';
import { UNIVERSE_NAMES } from '../../lib/universes';
import { UpdateDetail, UpdatePageFrame } from './UpdateDetail';

/** One monthly update of a universe: which stocks it added, removed and moved, and why. */
export function UniverseUpdatePage() {
  const { updateId = '' } = useParams<{ updateId: string }>();
  const { data: update, isPending, isError } = useUniverseUpdate(updateId);

  return (
    <UpdatePageFrame name="universe update" isPending={isPending} isError={isError}>
      {update && (
        <UpdateDetail
          title={`Universe update: ${UNIVERSE_NAMES[update.universe]}`}
          update={update}
          targetStocks={update.target_stocks}
          groups={[
            { title: 'Added', stocks: update.added },
            { title: 'Removed', stocks: update.removed },
            { title: 'Moved from the watchlist', stocks: update.moved },
          ]}
          unchangedText="No stock was added, removed or moved."
        />
      )}
    </UpdatePageFrame>
  );
}
