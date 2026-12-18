"""Each user's own brokerage account, reconciled against their Cadence books.

A live view of the user's Alpaca account next to their AI portfolios, strategy bots and
orchestrators (:mod:`.service`), the attribution of each mismatch to its likely source
(:mod:`.attribution`), and manual assignments of mismatches (:mod:`.assignments`). The
router in :mod:`cadence.api.routers.account` is a thin shell over them.
"""
