# Tasks

## 1. App

- [x] 1.1 Remove the choice from the build form with its type and tests; verify that the form sends a build request without `risk_profile`.
- [x] 1.2 Remove the entry from the portfolio's page and the field from the types; verify the page for an AI portfolio and a rules-based one.

## 2. Backend

- [x] 2.1 Remove the risk profile from the build, the rebalance, the agent and the name generator; verify that a stored build request with the value can still be read, that new names have no prefix and that the rendered prompts contain no placeholder.
- [x] 2.2 Remove it from the portfolio model, service, routes and schemas; verify that a build request with the value is accepted and that no response contains it.
- [x] 2.3 Add the migration; verify on a scratch database with all seeded prompts that only the described words change, that the downgrade restores the exact texts, that a second upgrade works, that sessions keep their versions and other metadata, and that an unknown wording stops it without a change.
- [x] 2.4 Update the purpose of the `portfolios` spec, which a delta cannot change; verify that no text, code or test outside older migrations, this migration and its tests, and the tests for old requests mentions the risk profile.

## 3. Checks of the whole change

- [x] 3.1 Run `ruff`, `mypy`, all backend tests, the frontend typecheck and all frontend tests; verify that everything passes.
- [x] 3.2 Build a portfolio and open its page in a browser against a migrated scratch database; verify the layout on desktop and phone width and that no request fails.
