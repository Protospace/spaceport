# Spaceport Robot Framework Tests

This directory contains an initial Robot Framework test scaffold for the Spaceport portal using the Browser library.

## Scope

The suites cover public entry points and the main member, instructor, and director journeys:
- public landing page, messaging UI, login validation, and password-reset entry
- logged-out access checks and browsing/filtering public classes
- member signup/onboarding/login, dashboard, account, training, access cards, transactions, paymaster, storage, member directory, courses, and classes
- instructor course/class forms and class attendance tools
- director admin dashboard, transactions, vetting, and member administration screens

The member suite registers a fresh member, completes onboarding, logs out, then logs back in with generated credentials. The role suite creates or refreshes dedicated instructor/director accounts and an instructor course/session fixture via Django ORM. The role journeys exercise writes only against dedicated fixture accounts: a Protocoin consumables spend, a fake $1 cash membership transaction, a director note update, and vetting the fixture member. They do not call PayPal or another payment processor. The fixture resets the payment test member's ledger at the start of each role-suite run; the registered member, role accounts, and course/session persist. Only run these suites against the disposable local database with external integrations disabled. The database should already contain a member so the registered test account is not the first-user administrator and an onboarding helper is available.

## Layout

- `tests/robot/pages/` page resources
- `tests/robot/resources/` shared Robot keywords, variables, and Python helper libraries
- `tests/robot/tests/` Robot suites
- `results/` local execution output

## Requirements

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r tests/robot/requirements.txt
rfbrowser init
```

## Running tests

```bash
robot -d results tests/robot/tests
robot -d results -i smoke tests/robot/tests
robot -d results tests/robot/tests/smoke.robot

# Run member journeys (registers a fresh member)
robot -d results tests/robot/tests/member_journeys.robot

# Run instructor and director journeys (seeds reusable local role fixtures)
robot -d results tests/robot/tests/role_journeys.robot
```

## Notes

- The suite targets a local Spaceport instance at `http://localhost:3000`; the API should also be available at port `8000`.
- Public smoke tests run without credentials. The member suite registers a new account each run; the role suite uses the reusable `robot.ui.instructor` and `robot.ui.director` fixtures.
- The API must run with `DEBUG=true` for local signup to be allowed. The signup form is only shown when Spaceport reports the request as local/on-site.
- Override the frontend test URL with `PORTAL_TEST_BASE_URL` if the dev frontend is not on port `3000`.
- The webclient accepts `REACT_APP_API_URL` and `REACT_APP_STATIC_URL` overrides when the API is not on its default port `8000`; set them before starting the frontend.
- **Do not point these tests at production or a shared database.** Account registration persists data, sends a welcome email, and may invoke configured LDAP/Discourse integrations. Use a disposable local database with those integrations disabled.
- Registration uses a generated `example.invalid` email and a fictional phone number. The test does not remove the created account.

## Reliability notes

Some public-page controls still require position-based selectors, especially in the messaging area. Adding stable `data-testid` attributes in the app would make these tests more robust.
