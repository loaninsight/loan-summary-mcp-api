# loan-summary-mcp-api

Standalone MCP + REST API service for LoanCalculator loan summaries.

This repo is **separate from** `loancalculatorapp`. It calls the existing microservices only.

## Live endpoints

Base URL: `https://loan-summary-mcp-api-5f08d324cefc.herokuapp.com`

| Purpose | Method | URL |
|---|---|---|
| Health check | GET | `/health` |
| Loan summary | GET | `/api/loans/summary?email=USER_EMAIL` |
| MCP endpoint | POST | `/mcp` |

See [ENDPOINTS.md](./ENDPOINTS.md) for Gagan's testing guide.

## Environment variables (Heroku)

```bash
heroku config:set \
  LOANCALCULATOR_BASE_URL=https://ayushiloancalculatorapp.herokuapp.com \
  MICROSERVICE_HOST_URL=https://ayushiloancalculatorappws.herokuapp.com \
  TICKER_ML_API_ENDPOINT=https://ml-rec-74e65f711ec7.herokuapp.com \
  MICROSERVICE_GUEST_USERNAME=guestMachineUser@ayushisoftware.com \
  MICROSERVICE_GUEST_PASSWORD='YOUR_GUEST_PASSWORD' \
  -a APP_NAME
```

## Cursor MCP config

Set `SERVER_API_KEY` on Heroku. Do not put that key in the React `VITE_*` env.

```json
{
  "mcpServers": {
    "loan-calculator": {
      "url": "https://loan-summary-mcp-api-5f08d324cefc.herokuapp.com/mcp",
      "headers": {
        "X-API-Key": "YOUR_SERVER_API_KEY"
      }
    }
  }
}
```

## Deploy

```bash
git push heroku main
```

Or run:

```bash
./deploy-heroku.sh
```

## AWS / ECS

`Dockerfile` and `loan-summary-mcp-api-task.json` are for ECR + ECS. Put **`SERVER_API_KEY`** in AWS Secrets Manager and wire it on the ECS task (not in React / `VITE_*`). `/mcp` requires `X-API-Key`; `/health` and `/api/*` stay open for the marketing site.

Do not use the older GitHub repo `loaninsight/python-mcp-server` — live code is **`loaninsight/loan-summary-mcp-api`**.
