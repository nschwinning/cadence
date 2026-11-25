## REMOVED Requirements

### Requirement: Shared brokerage notice

**Reason**: Each user now trades on their own Alpaca account with their own keys, so there is no
shared account to warn about.

**Migration**: The data that already existed keeps trading on the same Alpaca account, because
the deployment's keys are imported into the legacy owner's key set. Other users add their own
keys in Settings.
