import { useParams } from 'react-router-dom';
import { useWatchlistUpdate } from '../../api/watchlist';
import { UpdateDetail, UpdatePageFrame } from './UpdateDetail';

/** One weekly update of the watchlist: which stocks it added and removed, and why. */
export function WatchlistUpdatePage() {
  const { updateId = '' } = useParams<{ updateId: string }>();
  const { data: update, isPending, isError } = useWatchlistUpdate(updateId);

  return (
    <UpdatePageFrame name="watchlist update" isPending={isPending} isError={isError}>
      {update && (
        <UpdateDetail
          title="Watchlist update"
          update={update}
          targetStocks={update.target_size}
          groups={[
            { title: 'Added', stocks: update.added },
            { title: 'Removed', stocks: update.removed },
          ]}
          unchangedText="No stock was added or removed."
        />
      )}
    </UpdatePageFrame>
  );
}
