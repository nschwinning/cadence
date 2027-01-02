# Tasks

## 1. App

- [x] 1.1 Remove the panel, its API client, types and tests from the Assets page; verify that the page shows every other section for a stock universe, an empty universe and Crypto.
- [x] 1.2 Remove the evaluation from the texts of the Admin page and the Health section; verify the warning about a retired recommender model.

## 2. Backend

- [x] 2.1 Remove the routes, schemas, agent, service functions, model and error with their tests; verify that both routes answer 404 or 405 and that adding, recommending and checking an asset still work.
- [x] 2.2 Add the migration that drops the table; verify upgrade, downgrade and a second upgrade on a scratch database, including the downgrade of the two earlier universe migrations.
- [x] 2.3 Update the README and `docs/environments.md`; verify that no text, code or test mentions the universe evaluation outside older migrations.

## 3. Checks of the whole change

- [x] 3.1 Run `ruff`, `mypy`, all backend tests, the frontend typecheck and all frontend tests; verify that everything passes.
- [x] 3.2 Open the Assets and Admin pages in a browser against a migrated scratch database; verify the layout on desktop and phone width and that no request fails.
