## ADDED Requirements

### Requirement: AI build form offers churn control

The AI portfolio build form SHALL offer a "Reduce churn" checkbox, ticked by default. While it is ticked, the form SHALL show three editable fields, pre-filled with their defaults:
- minimum trade size in dollars (100);
- drift band in percentage points (2);
- minimum holding period in days (5).

The form SHALL explain that 0 turns that rule off. It SHALL block submission while a value is outside its allowed range. It SHALL send the drift band as a fraction, so 2 points becomes 0.02. When the checkbox is unticked, the form SHALL hide the fields and send churn control as off.

#### Scenario: Default build is opted in

- **WHEN** a user opens the build form and submits without touching churn control
- **THEN** the request SHALL enable churn control with a minimum trade size of 100, a drift band of 0.02 and a minimum holding period of 5

#### Scenario: Opting out

- **WHEN** a user unticks "Reduce churn"
- **THEN** the three fields SHALL be hidden and the request SHALL send churn control as off

#### Scenario: Invalid value blocks submit

- **WHEN** a user enters a drift band of 60 points
- **THEN** the form SHALL show the field as invalid and SHALL NOT submit

### Requirement: Show and edit churn control from the session detail view

The session detail view SHALL show the session's churn-control setting: "Off", or the three values (minimum trade, drift band in points, minimum holding period in days), with a rule set to 0 shown as off. A user who may act on the session SHALL be able to open an editor from there. The editor SHALL let them switch churn control on or off and change the three values, using the same validation as the build form. Saving SHALL send the change, show in-flight and error states, and refresh the displayed setting on success. The view SHALL state that changes apply from the next rebalance. A user who may not act on the session SHALL see the setting without the editor.

#### Scenario: Enable on an existing session

- **WHEN** a user who may act on an opted-out session opens the editor, turns churn control on and saves
- **THEN** the change SHALL be sent and the detail view SHALL show the new values

#### Scenario: Read-only viewer

- **WHEN** a user who may not act on the session views it
- **THEN** the churn-control setting SHALL be shown and no editor SHALL be offered

#### Scenario: Save fails

- **WHEN** saving the churn-control change fails
- **THEN** the editor SHALL show an error and the displayed setting SHALL stay unchanged

### Requirement: Run detail shows orders held by churn control

The AI run detail view SHALL show a "Held by churn control" card when the run held back orders. The card SHALL list each held order's ticker, side, notional and rule in plain words (minimum holding period, drift band, minimum trade size, cash cap). It SHALL be kept separate from the "Skipped / not executed" orders. The card SHALL NOT be shown when the run held nothing back.

#### Scenario: Holds listed

- **WHEN** a user opens a rebalance run that held back a drift-band trim of AAPL
- **THEN** the "Held by churn control" card SHALL list AAPL with its side, notional and "Drift band"

#### Scenario: No holds

- **WHEN** a user opens a run with no held-back orders
- **THEN** no "Held by churn control" card SHALL be shown
