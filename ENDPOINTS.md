# Endpoints — Loan Summary MCP Service

This is a **separate repo/service**. It does not modify `loancalculatorapp`.

## Base URL

`https://loan-summary-mcp-api-5f08d324cefc.herokuapp.com`

## 1. Health check

```
GET /health
```

```bash
curl https://loan-summary-mcp-api-5f08d324cefc.herokuapp.com/health
```

## 2. User activity (marketing charts)

Active users and new adopters for Daily / Weekly / Monthly series.

```
GET /api/users/activity
```

```bash
curl https://loan-summary-mcp-api-5f08d324cefc.herokuapp.com/api/users/activity
```

`Daily` is Sunday–Saturday (last 7 days). `Weekly` is the last 12 weeks (W1 oldest). `Monthly` is calendar months of the current year.

`newAdopters` are new `user_account_info` rows in each bucket. `activeUsers` is the running total of those registrations in the visible window (Spring Session is not used; it only stores current logins).

## 3. System stats (hero tiles)

```
GET /api/system/stats
```

```bash
curl https://loan-summary-mcp-api-5f08d324cefc.herokuapp.com/api/system/stats
```

| Field | Description |
|---|---|
| `stats.activeUsers` | Rows in `user_account_info` (registered users) |
| `stats.calculations` | Rows in `loanapp` |
| `stats.loansAnalyzed` | Rows in `loan` |
| `stats.topLoanCount` / `topLoanName` | Most common `loan.loan_type` |

## 4. Users by country (global map)

`totalUsers` / `totalLoans` match Quick Looks (`user_account_info` and `loan` row counts). Country chips still group distinct emails on mapped loans.

```
GET /api/users/by-country
```

```bash
curl https://loan-summary-mcp-api-5f08d324cefc.herokuapp.com/api/users/by-country
```

| Field | Description |
|---|---|
| `totalUsers` | Rows in `user_account_info` (same as Quick Looks Active Users) |
| `totalLoans` | Rows in `loan` (same as Loans Analyzed) |
| `countries[].country` | Display name |
| `countries[].iso3` / `isoNumeric` | ISO codes for choropleth matching (`EUR` is a Europe marker) |
| `countries[].userCount` | Distinct users |
| `countries[].loanCount` | Loans in that country |

## 5. Loan summary (main test endpoint)

Returns all existing loans + summary totals for a user.

```
GET /api/loans/summary?email=USER_EMAIL
GET /api/loans/summary?email=all
```

Use `email=all` on the non-authenticated marketing site to aggregate every loan in the database.

```bash
curl "https://loan-summary-mcp-api-5f08d324cefc.herokuapp.com/api/loans/summary?email=all"
curl "https://loan-summary-mcp-api-5f08d324cefc.herokuapp.com/api/loans/summary?email=guestMachineUser@ayushisoftware.com"
```

### Response fields

| Field | Description |
|---|---|
| `success` | `true` if the call worked |
| `email` | User email queried |
| `loanCount` | Number of loans found |
| `loans` | List of loan records from graph service |
| `categorySummary` | Totals grouped by loan type |
| `summary` | Aggregated totals |
| `source` | Always `graph-microservice` |

## Required Heroku config

| Variable | Value |
|---|---|
| `LOANCALCULATOR_BASE_URL` | `https://ayushiloancalculatorapp.herokuapp.com` |
| `MICROSERVICE_HOST_URL` | `https://ayushiloancalculatorappws.herokuapp.com` |
| `MICROSERVICE_GUEST_USERNAME` | `guestMachineUser@ayushisoftware.com` |
| `MICROSERVICE_GUEST_PASSWORD` | guest machine password (must be set on Heroku) |
| `TICKER_ML_API_ENDPOINT` | `https://ml-rec-74e65f711ec7.herokuapp.com` |
| `CORS_ALLOW_ORIGINS` | optional; defaults include `https://www.loaninsight.online` |
| `SERVER_API_KEY` | required for `/mcp` clients (`X-API-Key` or `Authorization: Bearer`). Not used by the React site. |

## Browser / React usage

Marketing site charts call:

```
GET /api/loans/summary?email=all
GET /api/users/activity
GET /api/system/stats
GET /api/users/by-country
```

CORS is enabled for `www.loaninsight.online` so the React frontend can `fetch` these REST endpoints from the browser. Do **not** put `SERVER_API_KEY` in Vite/`VITE_*` — it would ship in public JS.

## MCP clients

When `SERVER_API_KEY` is set, `/mcp` requires:

```
X-API-Key: <the Heroku config value>
```

or `Authorization: Bearer <the Heroku config value>`. `/health` and `/api/*` stay open for the marketing site.

## GitHub repo

https://github.com/loaninsight/loan-summary-mcp-api
