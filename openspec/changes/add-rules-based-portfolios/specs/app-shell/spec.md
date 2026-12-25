# Spec Delta

## ADDED Requirements

### Requirement: Choosing who manages a new portfolio

While the deployment offers rules-based portfolios, the "New portfolio" control on the Portfolios page
SHALL open a dialog that first asks whether AI or technical rules manage the portfolio, with AI
preselected. It SHALL explain both in one or two sentences, SHALL mark technical rules as an
experiment that did not pass all checks of its backtest, and SHALL state that the choice cannot be
changed later. Otherwise the dialog SHALL show the AI build form without a choice.

#### Scenario: Default choice

- **WHEN** a user opens the dialog
- **THEN** AI SHALL be selected and the existing AI build form SHALL be shown

#### Scenario: Choosing technical rules

- **WHEN** a user chooses technical rules
- **THEN** the note about the experiment and the form for a rules-based portfolio SHALL be shown

#### Scenario: Not offered

- **WHEN** the deployment does not offer rules-based portfolios and a user opens the dialog
- **THEN** the AI build form SHALL be shown and technical rules SHALL NOT be mentioned

### Requirement: Rules-based portfolio form

The form for a rules-based portfolio SHALL let the user choose between the rules with indicators
(preselected) and without, and SHALL explain the difference and state that it cannot be changed later.
Besides this it SHALL offer only the capital, the benchmark, the stop-loss,
churn control and the savings plan, with the same defaults as the AI build form. It SHALL state that
the portfolio holds stocks only and trades monthly. It SHALL say that the stop-loss was not part of
the backtest.

#### Scenario: Reading the rules

- **WHEN** a user opens the form
- **THEN** it SHALL state in plain words when the chosen rule version buys, keeps and sells a stock and when money stays in cash

#### Scenario: Choosing the rules without indicators

- **WHEN** a user chooses the rules without indicators and submits the form
- **THEN** the UI SHALL request a portfolio with that rule version

#### Scenario: Build with defaults

- **WHEN** a user submits the form without changes
- **THEN** the UI SHALL request a rules-based portfolio with indicators, 10,000 USD, the S&P 500 benchmark, no stop-loss and churn control on

#### Scenario: Capital below the minimum

- **WHEN** a user enters less than 5,000 USD
- **THEN** the form SHALL name the minimum and SHALL NOT submit

### Requirement: Rules-based portfolios in lists and details

Portfolio lists and the detail view SHALL state whether AI, rules with indicators or rules without
indicators manage a portfolio. For
a rules-based portfolio the detail view SHALL hide everything that only concerns AI: signals, risk
profile, learning feedback and prompt version. Its run page SHALL show the ranking and the reason for each
decision in place of the AI's reasoning.

#### Scenario: Telling portfolios apart

- **WHEN** a user has one portfolio of each rule version and one AI portfolio and opens the list
- **THEN** each SHALL be labelled with what manages it

#### Scenario: Reading a run

- **WHEN** a user opens a completed rebalance of a rules-based portfolio
- **THEN** each stock bought, kept or sold SHALL be shown with its rank, its indicators and the reason

## MODIFIED Requirements

### Requirement: AI build form asset scope and default capital

The AI portfolio build form SHALL be shown in the portfolio creation dialog of the Portfolios page while AI is selected or no choice is offered (see "Choosing who manages a new portfolio") and presented in that modal dialog rather than rendered inline on the page, so the page is not cluttered by the form when the user is not building a portfolio; the modal SHALL be dismissible via an explicit close control, a click on the backdrop, and the Escape key. The build form SHALL NOT offer a choice to disable rebalancing entirely — every AI portfolio is enrolled in rebalancing automatically — but SHALL present the **rebalance cadence** as a radio group of exactly three options — daily, weekly, and monthly — from which the user MUST select exactly one before the form can be submitted; the form SHALL NOT pre-select a cadence on the user's behalf, and SHALL prevent submission until a cadence is chosen, then SHALL send the chosen cadence with the build request so the resulting session is rebalanced at that cadence. The AI portfolio build form SHALL let the user choose the portfolio's asset scope — stocks only, crypto only, or both — defaulting to both, and SHALL let the user choose the session's benchmark from the fixed benchmark catalog, defaulting to S&P 500. The form SHALL also let the user choose the session's **AI model** from the fixed model catalog, defaulting to the configured default model. The form SHALL also let the user opt the portfolio into the **technical-indicator trend strategy** via a toggle that defaults to **off**. The form SHALL also let the user opt the portfolio into **company fundamentals** via a toggle that defaults to **off**, which when enabled supplies the session's rebalance agent with per-ticker company financials. The form SHALL also let the user opt the portfolio into the **price-ML signal** via a toggle that defaults to **off**, which when enabled supplies the session's rebalance agent with a per-ticker learned price-direction estimate. The form SHALL also let the user opt the portfolio into **news sentiment** via a toggle that defaults to **off**, which when enabled supplies the session's rebalance agent with per-ticker recent-news tone. The form SHALL also let the user opt the portfolio into **including watchlist assets** via a toggle that defaults to **off**, which when enabled adds the user's watchlist-membership assets to the candidate universe the session's AI picks from. The form SHALL also let the user opt the portfolio into an **automatic hard stop-loss** via a toggle that defaults to **off**, and SHALL let the user set the **stop-loss threshold percentage** (defaulting to the configured default) that applies when the stop-loss is enabled; the threshold control MAY be hidden or disabled while the stop-loss toggle is off. The form SHALL also let the user opt the portfolio into **portfolio risk guardrails** via a toggle that defaults to **off**, and SHALL let the user set the guardrail parameters that apply when the guardrails are enabled — the **maximum percentage per asset**, the **maximum percentage per asset class**, the **minimum number of positions**, and the **maximum invested percentage** (cash buffer) — each defaulting to its configured default; the guardrail parameter controls MAY be hidden or disabled while the guardrail toggle is off. The form SHALL also let the user opt the portfolio into **learning feedback** via a toggle that defaults to **off**, which when enabled informs the session's rebalance agent of its own recent prior-run outcomes, and SHALL let the user set the **learning window** (number of recent days, defaulting to the configured default) that applies when learning feedback is enabled; the window control MAY be hidden or disabled while the learning-feedback toggle is off. The form's allocated-capital input SHALL default to the configured default amount (10,000). The chosen asset scope SHALL be sent with the build request so the resulting portfolio is restricted to the selected asset types, the chosen benchmark SHALL be sent with the build request so the session is compared against it, the chosen model SHALL be sent with the build request so the session's AI runs execute on it, the technical-indicator opt-in SHALL be sent with the build request so the resulting session applies (or omits) the trend strategy accordingly, the company-fundamentals opt-in SHALL be sent with the build request so the resulting session enables (or omits) the fundamentals block accordingly, the price-ML opt-in SHALL be sent with the build request so the resulting session enables (or omits) the price-ML block accordingly, the news-sentiment opt-in SHALL be sent with the build request so the resulting session enables (or omits) the sentiment block accordingly, the watchlist-inclusion opt-in SHALL be sent with the build request so the resulting session includes (or omits) watchlist assets in its candidate universe accordingly, the stop-loss opt-in and (when enabled) threshold SHALL be sent with the build request so the resulting session applies (or omits) the automatic stop-loss accordingly, and the risk-guardrail opt-in and (when enabled) its parameters SHALL be sent with the build request so the resulting session applies (or omits) the guardrails accordingly, and the learning-feedback opt-in and (when enabled) its window SHALL be sent with the build request so the resulting session enables (or omits) learning feedback accordingly.

#### Scenario: Opening the build form opens a modal

- **WHEN** a user activates the "New portfolio" control on the Portfolios page
- **THEN** the build form SHALL be presented in a modal dialog overlaying the page rather than inline

#### Scenario: Dismissing the build modal

- **WHEN** the build modal is open and the user activates its close control, clicks the backdrop, or presses the Escape key
- **THEN** the modal SHALL be dismissed and the Portfolios page SHALL be shown without the form

#### Scenario: Form offers no daily-rebalancing choice

- **WHEN** a user opens the AI portfolio build form
- **THEN** the form SHALL NOT present any control to disable rebalancing, and SHALL present a rebalance-cadence radio group of daily, weekly, and monthly from which exactly one must be selected, whose value is sent with the build request

#### Scenario: Default form values

- **WHEN** a user opens the AI portfolio build form
- **THEN** the capital input SHALL default to 10,000, the asset scope SHALL default to both (stocks and crypto), the benchmark SHALL default to S&P 500, the model SHALL default to the configured default model, the technical-indicator trend-strategy toggle SHALL default to off, the company-fundamentals toggle SHALL default to off, the price-ML toggle SHALL default to off, the news-sentiment toggle SHALL default to off, the include-watchlist-assets toggle SHALL default to off, the automatic stop-loss toggle SHALL default to off, the risk-guardrails toggle SHALL default to off, the learning-feedback toggle SHALL default to off, and the learning-window control SHALL default to the configured default, and the rebalance-cadence radio group SHALL have no option pre-selected

#### Scenario: Selecting an asset scope

- **WHEN** a user selects stocks only (or crypto only) and submits the build form
- **THEN** the UI SHALL send the selected asset scope with the build request

#### Scenario: Selecting a benchmark

- **WHEN** a user selects a benchmark from the catalog and submits the build form
- **THEN** the UI SHALL send the selected benchmark with the build request

#### Scenario: Selecting a model

- **WHEN** a user selects a model from the model catalog and submits the build form
- **THEN** the UI SHALL send the selected model with the build request so the resulting session's AI runs execute on it

#### Scenario: Opting into the technical-indicator trend strategy

- **WHEN** a user enables the technical-indicator trend-strategy toggle and submits the build form
- **THEN** the UI SHALL send the technical-indicator opt-in with the build request so the resulting session applies the trend strategy

#### Scenario: Leaving the trend strategy off

- **WHEN** a user submits the build form without enabling the technical-indicator toggle
- **THEN** the UI SHALL send the build request with the opt-in off so the resulting session does not apply the trend strategy

#### Scenario: Opting into company fundamentals

- **WHEN** a user enables the company-fundamentals toggle and submits the build form
- **THEN** the UI SHALL send the company-fundamentals opt-in with the build request so the resulting session supplies the fundamentals block to its rebalance agent

#### Scenario: Leaving company fundamentals off

- **WHEN** a user submits the build form without enabling the company-fundamentals toggle
- **THEN** the UI SHALL send the build request with the fundamentals opt-in off so the resulting session supplies no fundamentals block

#### Scenario: Opting into the price-ML signal

- **WHEN** a user enables the price-ML toggle and submits the build form
- **THEN** the UI SHALL send the price-ML opt-in with the build request so the resulting session supplies the price-ML block to its rebalance agent

#### Scenario: Leaving the price-ML signal off

- **WHEN** a user submits the build form without enabling the price-ML toggle
- **THEN** the UI SHALL send the build request with the price-ML opt-in off so the resulting session supplies no price-ML block

#### Scenario: Opting into news sentiment

- **WHEN** a user enables the news-sentiment toggle and submits the build form
- **THEN** the UI SHALL send the news-sentiment opt-in with the build request so the resulting session supplies the sentiment block to its rebalance agent

#### Scenario: Leaving news sentiment off

- **WHEN** a user submits the build form without enabling the news-sentiment toggle
- **THEN** the UI SHALL send the build request with the news-sentiment opt-in off so the resulting session supplies no sentiment block

#### Scenario: Opting into including watchlist assets

- **WHEN** a user enables the include-watchlist-assets toggle and submits the build form
- **THEN** the UI SHALL send the watchlist-inclusion opt-in with the build request so the resulting session includes the user's watchlist-membership assets in its candidate universe

#### Scenario: Leaving watchlist assets off

- **WHEN** a user submits the build form without enabling the include-watchlist-assets toggle
- **THEN** the UI SHALL send the build request with the watchlist-inclusion opt-in off so the resulting session's candidate universe excludes watchlist-membership assets

#### Scenario: Opting into the automatic stop-loss

- **WHEN** a user enables the automatic stop-loss toggle, sets a threshold percentage, and submits the build form
- **THEN** the UI SHALL send the stop-loss opt-in and the chosen threshold with the build request so the resulting session applies the automatic stop-loss

#### Scenario: Leaving the stop-loss off

- **WHEN** a user submits the build form without enabling the automatic stop-loss toggle
- **THEN** the UI SHALL send the build request with the stop-loss off so the resulting session does not apply an automatic stop-loss

#### Scenario: Opting into the risk guardrails

- **WHEN** a user enables the risk-guardrails toggle, sets the maximum-per-asset, maximum-per-class, minimum-positions, and maximum-invested values, and submits the build form
- **THEN** the UI SHALL send the guardrail opt-in and the chosen parameters with the build request so the resulting session applies the guardrails

#### Scenario: Leaving the guardrails off

- **WHEN** a user submits the build form without enabling the risk-guardrails toggle
- **THEN** the UI SHALL send the build request with the guardrails off so the resulting session applies no allocation caps

#### Scenario: Opting into learning feedback

- **WHEN** a user enables the learning-feedback toggle, sets a learning window, and submits the build form
- **THEN** the UI SHALL send the learning-feedback opt-in and the chosen window with the build request so the resulting session enables learning feedback with that window

#### Scenario: Leaving learning feedback off

- **WHEN** a user submits the build form without enabling the learning-feedback toggle
- **THEN** the UI SHALL send the build request with learning feedback off so the resulting session does not apply learning feedback

#### Scenario: Selecting a rebalance cadence

- **WHEN** a user selects one of the daily, weekly, or monthly cadence radio options and submits the build form
- **THEN** the UI SHALL send the selected cadence with the build request

#### Scenario: Cadence selection is required to submit

- **WHEN** a user attempts to submit the build form without having selected a rebalance cadence
- **THEN** the form SHALL prevent submission until the user selects exactly one cadence

### Requirement: Show and switch a session's asset scope from the detail view

The paper-trading session detail view SHALL display the session's current asset scope (stocks, crypto, or both) as a labeled fact alongside the session's other configuration facts. For rules-based portfolios the scope SHALL be shown as stocks without a control to change it. For all other sessions the detail view SHALL let the user change the session's scope to any supported scope at any time, presenting the available scopes for selection with the session's current scope shown as selected. When the selected scope change would liquidate currently-held positions — a narrowing that excludes the asset class of one or more open positions — the UI SHALL warn the user that those holdings will be sold and SHALL require the user to explicitly confirm before the change is requested; if the user does not confirm, no change SHALL be requested and the session's displayed scope SHALL remain unchanged. A scope change that would liquidate nothing (a widening, or a narrowing that excludes no held position) SHALL NOT require such a warning. On confirming a change, the UI SHALL request the change and, on success, refresh the session's scope-dependent figures (at least the displayed scope and the session's value and KPI figures, which a narrowing liquidation can move). While the change is in flight the control SHALL indicate progress, and a failed change SHALL surface an error without leaving the view in an inconsistent state.

#### Scenario: Scope shown on the detail view

- **WHEN** a user opens a paper-trading session's detail view
- **THEN** the view SHALL display the session's current asset scope (stocks, crypto, or both)

#### Scenario: Change the scope from the detail view

- **WHEN** a user selects a different scope on the session detail view and confirms
- **THEN** the UI SHALL request the change and, on success, refresh the displayed scope and the session's value/KPI figures

#### Scenario: Warn and confirm before a narrowing that liquidates holdings

- **WHEN** a user selects a scope change that would sell one or more currently-held positions whose asset class the new scope excludes
- **THEN** the UI SHALL warn the user that those holdings will be liquidated and SHALL request the change only after the user explicitly confirms

#### Scenario: Declining the warning cancels the change

- **WHEN** the UI warns about a liquidating scope change and the user does not confirm
- **THEN** the UI SHALL NOT request the change and the session's displayed scope SHALL remain unchanged

#### Scenario: Non-liquidating change needs no warning

- **WHEN** a user selects a scope change that would sell no currently-held position (a widening, or a narrowing that excludes nothing held)
- **THEN** the UI SHALL request the change without requiring a liquidation warning

#### Scenario: Current scope preselected

- **WHEN** a user opens the scope control on the session detail view
- **THEN** the control SHALL present the supported scopes with the session's current scope selected

#### Scenario: Failed change surfaces an error

- **WHEN** a scope change request fails
- **THEN** the UI SHALL surface an error and leave the session's displayed scope unchanged

#### Scenario: Fixed scope of a rules-based portfolio

- **WHEN** a user opens the detail view of a rules-based portfolio
- **THEN** the scope SHALL be shown as stocks and no scope control SHALL be offered

### Requirement: Session AI cost KPI tile

For AI-managed sessions, the session-detail performance KPI group SHALL include an "AI cost" tile that displays the session's cumulative AI cost in US dollars. When no cost value is available (the cost source is unconfigured, errored, or the session has no attributed spend), the tile SHALL render a neutral placeholder rather than a zero or an error. For rules-based portfolios the tile SHALL NOT be shown.

#### Scenario: Tile shows the cost when available

- **WHEN** the session KPIs include an AI cost value
- **THEN** the session-detail page shows an "AI cost" tile formatted as a USD amount

#### Scenario: Tile shows a placeholder when the cost is unavailable

- **WHEN** the session KPIs carry no AI cost value
- **THEN** the "AI cost" tile renders a neutral placeholder (an em dash), not `$0.00` or an error

#### Scenario: No tile for a rules-based portfolio

- **WHEN** a user opens the detail view of a rules-based portfolio
- **THEN** no "AI cost" tile SHALL be shown

### Requirement: Switch a session's AI model from the detail view

For AI-managed sessions, the paper-trading session detail view SHALL show the session's AI model and let the user change it to any non-retired model in the catalog, with retired models shown as such and not selectable. On confirming, the UI SHALL request the change and refresh the session on success; while in flight the control SHALL indicate progress, and a failure SHALL surface an error leaving the displayed model unchanged. The control SHALL be unavailable for archived sessions and SHALL NOT be shown for rules-based portfolios.

#### Scenario: Change the model

- **WHEN** a user selects another model on a session on a retired model and confirms
- **THEN** the UI SHALL request the change and, on success, show the new model

#### Scenario: Retired models are not choosable

- **WHEN** a user opens the model control
- **THEN** retired catalog models SHALL be marked retired and SHALL NOT be selectable

#### Scenario: Failed change surfaces an error

- **WHEN** the change request fails
- **THEN** the UI SHALL surface an error and leave the displayed model unchanged

#### Scenario: No model control for a rules-based portfolio

- **WHEN** a user opens the detail view of a rules-based portfolio
- **THEN** neither a model nor a model control SHALL be shown
