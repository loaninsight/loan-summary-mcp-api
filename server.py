import math
import os
from collections import defaultdict
from datetime import date, datetime
from typing import Any
from urllib.parse import urlparse

import httpx
import psycopg2
from fastmcp import FastMCP
from psycopg2.extras import RealDictCursor
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.middleware.base import BaseHTTPMiddleware
import hmac

LOANCALCULATOR_BASE_URL = os.getenv(
    "LOANCALCULATOR_BASE_URL",
    "https://ayushiloancalculatorapp.herokuapp.com",
).rstrip("/")
MICROSERVICE_HOST_URL = os.getenv(
    "MICROSERVICE_HOST_URL",
    "https://ayushiloancalculatorappws.herokuapp.com",
).rstrip("/")
TICKER_ML_API_ENDPOINT = os.getenv(
    "TICKER_ML_API_ENDPOINT",
    "https://ml-rec-74e65f711ec7.herokuapp.com",
).rstrip("/")
DATABASE_URL = os.getenv("DATABASE_URL", "")
MICROSERVICE_GUEST_USERNAME = os.getenv(
    "MICROSERVICE_GUEST_USERNAME",
    "guestMachineUser@ayushisoftware.com",
)
MICROSERVICE_GUEST_PASSWORD = os.getenv("MICROSERVICE_GUEST_PASSWORD", "")
# MCP clients must send this. React marketing REST stays on CORS only.
SERVER_API_KEY = os.getenv("SERVER_API_KEY", "")

LOAN_COLUMNS = """
    loan_id,
    loan_amt,
    apr,
    int_rate,
    mthly_paymt,
    num_of_yrs,
    loan_type,
    loan_denom,
    email,
    region,
    vin,
    start_date,
    lender,
    st,
    username
"""

LOAN_QUERY = f"""
SELECT
{LOAN_COLUMNS}
FROM loan
WHERE lower(email) = lower(%s)
ORDER BY loan_id
"""

LOAN_QUERY_ALL = f"""
SELECT
{LOAN_COLUMNS}
FROM loan
ORDER BY loan_id
"""

mcp = FastMCP(
    "Loan Calculator MCP",
    instructions=(
        "MCP server for the LoanCalculator website. Use these tools to check site "
        "health, fetch loan summaries, user activity, system stats, users by "
        "country, call loan microservices, and fetch ticker data."
    ),
)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=30.0, follow_redirects=True)


def _serialize_value(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _build_summary(loans: list[dict[str, Any]]) -> dict[str, Any]:
    if not loans:
        return {
            "totalAmount": 0.0,
            "monthlyAmount": 0.0,
            "loanCount": 0,
            "maximumNumOfYear": 0,
            "region": None,
            "denomination": None,
            "message": "No loans found for this user.",
        }

    total_amount = sum(float(loan.get("amount") or 0) for loan in loans)
    monthly_amount = sum(float(loan.get("monthlyPayment") or 0) for loan in loans)
    max_years = max(int(loan.get("numberOfYears") or 0) for loan in loans)

    return {
        "totalAmount": round(total_amount, 2),
        "monthlyAmount": round(monthly_amount, 2),
        "loanCount": len(loans),
        "maximumNumOfYear": max_years,
        "region": loans[0].get("region"),
        "denomination": loans[0].get("loanDenomination"),
    }


def _build_category_summary(loans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"loanType": "", "count": 0, "totalAmount": 0.0}
    )
    for loan in loans:
        loan_type = loan.get("loanType") or "Unknown"
        entry = grouped[loan_type]
        entry["loanType"] = loan_type
        entry["count"] += 1
        entry["totalAmount"] = round(
            float(entry["totalAmount"]) + float(loan.get("amount") or 0),
            2,
        )
    return list(grouped.values())


def _safe_float(value: Any) -> float:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return number


def _loan_row_to_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "loanId": row["loan_id"],
        "name": row.get("username"),
        "lender": row.get("lender"),
        "state": row.get("st"),
        "region": row.get("region"),
        "amount": _safe_float(row.get("loan_amt")),
        "apr": _safe_float(row.get("apr")),
        "interestRate": _safe_float(row.get("int_rate")),
        "monthlyPayment": _safe_float(row.get("mthly_paymt")),
        "numberOfYears": int(row.get("num_of_yrs") or 0),
        "loanType": row.get("loan_type"),
        "loanDenomination": row.get("loan_denom"),
        "email": row.get("email"),
        "vin": row.get("vin"),
        "startDate": _serialize_value(row.get("start_date")),
    }


def fetch_loans_summary_from_db(email: str) -> dict[str, Any]:
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured on the server")

    query_all = email.lower() == "all"
    with psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor) as connection:
        with connection.cursor() as cursor:
            if query_all:
                cursor.execute(LOAN_QUERY_ALL)
            else:
                cursor.execute(LOAN_QUERY, (email,))
            rows = cursor.fetchall()

    loans = [_loan_row_to_dict(row) for row in rows]

    return {
        "success": True,
        "email": "all" if query_all else email,
        "loanCount": len(loans),
        "loans": loans,
        "categorySummary": _build_category_summary(loans),
        "summary": _build_summary(loans),
        "source": "postgres-database",
    }


async def _microservice_login(client: httpx.AsyncClient) -> str:
    if not MICROSERVICE_GUEST_PASSWORD:
        raise RuntimeError("MICROSERVICE_GUEST_PASSWORD is not configured on the server")

    response = await client.post(
        f"{MICROSERVICE_HOST_URL}/login/login",
        data={
            "username": MICROSERVICE_GUEST_USERNAME,
            "password": MICROSERVICE_GUEST_PASSWORD,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    response.raise_for_status()
    token = response.headers.get("x-auth-token") or response.headers.get("X-Auth-Token")
    if not token:
        raise RuntimeError("Microservice login succeeded but no X-Auth-Token was returned")
    return token


async def fetch_loans_summary(email: str) -> dict[str, Any]:
    email = email.strip()
    if not email:
        raise ValueError("email is required")

    if email.lower() == "all":
        if not DATABASE_URL:
            raise ValueError(
                "email=all requires DATABASE_URL; aggregate queries are database-only"
            )
        return fetch_loans_summary_from_db("all")

    if DATABASE_URL:
        return fetch_loans_summary_from_db(email)

    async with _client() as client:
        token = await _microservice_login(client)
        graph_response = await client.get(
            f"{MICROSERVICE_HOST_URL}/graph/graph",
            params={"userEmail": email},
            headers={"x-auth-token": token},
        )
        graph_response.raise_for_status()
        graph_data = graph_response.json()

    loan_table = graph_data.get("loanTable") or []
    loan_graph = graph_data.get("loanGraph") or []
    total_amount = sum(float(item.get("amount", 0) or 0) for item in loan_table)

    return {
        "success": True,
        "email": email,
        "loanCount": len(loan_table),
        "loans": loan_table,
        "categorySummary": [
            {
                "loanType": item.get("loanName"),
                "totalAmount": item.get("amount"),
                "loanPercentage": item.get("loanPercentage"),
                "loanDenomination": item.get("loanDenomination"),
            }
            for item in loan_graph
        ],
        "summary": {
            "totalAmount": total_amount,
            "loanCount": len(loan_table),
            "message": "Summary generated from graph microservice",
        },
        "source": "graph-microservice",
    }


@mcp.tool()
async def check_website_health() -> dict[str, Any]:
    """Check whether the main LoanCalculator website is reachable."""
    async with _client() as client:
        response = await client.get(LOANCALCULATOR_BASE_URL)
        return {
            "url": LOANCALCULATOR_BASE_URL,
            "status_code": response.status_code,
            "reachable": response.status_code < 500,
        }


@mcp.tool()
async def get_loans_summary(email: str) -> dict[str, Any]:
    """Return a summary of all existing loans for a user."""
    return await fetch_loans_summary(email)


@mcp.tool()
async def calculate_loan(
    loan_amount: float,
    apr: float,
    lender: str,
    state: str,
    region: str,
    number_of_years: int,
    loan_type: str,
    name: str,
) -> dict[str, Any]:
    """Calculate a loan using the LoanCalculator microservice."""
    async with _client() as client:
        token = await _microservice_login(client)
        response = await client.get(
            f"{MICROSERVICE_HOST_URL}/calculate/calculateloan",
            params={
                "airVal": apr,
                "lender": lender,
                "loanAmt": loan_amount,
                "state": state,
                "region": region,
                "numOfYears": number_of_years,
                "loanType": loan_type,
                "name": name,
            },
            headers={"x-auth-token": token},
        )
        response.raise_for_status()
        return response.json()


@mcp.tool()
async def get_ticker_feed(user_id: str = "") -> dict[str, Any]:
    """Fetch public or personalized ticker recommendations from the ML service."""
    async with _client() as client:
        if user_id.strip():
            url = f"{TICKER_ML_API_ENDPOINT}/feed/{user_id.strip()}"
        else:
            url = f"{TICKER_ML_API_ENDPOINT}/feed/public"
        response = await client.get(url)
        response.raise_for_status()
        return response.json()


def _require_database() -> None:
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is not configured on the server")


def _scalar_count(cursor, connection, sql: str, default: int = 0) -> int:
    try:
        cursor.execute(sql)
        row = cursor.fetchone()
        if not row:
            return default
        return int(row["count"] or 0)
    except Exception:
        connection.rollback()
        return default


def _fill_buckets(
    cursor, connection, sql: str, key: str, buckets: list[int], offset: int = 0
) -> None:
    try:
        cursor.execute(sql)
        for row in cursor.fetchall():
            idx = int(row[key]) + offset
            if 0 <= idx < len(buckets):
                buckets[idx] = int(row["count"] or 0)
    except Exception:
        connection.rollback()


def _cumulative(values: list[int]) -> list[int]:
    running = 0
    totals: list[int] = []
    for value in values:
        running += value
        totals.append(running)
    return totals


def fetch_user_activity_from_db() -> dict[str, Any]:
    """Chart series from user_account_info.

    New adopters = registrations in each bucket.
    Active users = running total of those registrations in the visible window.
    spring_session is not used: it only holds current logins, so one line was always ~0.
    Weekly buckets are the last 12 weeks (W1 oldest), not ISO weeks 1–12 of the year.
    """
    _require_database()

    monthly_new_adopters = [0] * 12
    weekly_new_adopters = [0] * 12
    daily_new_adopters = [0] * 7

    with psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor) as connection:
        with connection.cursor() as cursor:
            _fill_buckets(
                cursor,
                connection,
                """
                SELECT EXTRACT(MONTH FROM registration_start_date) as month, COUNT(*) as count
                FROM user_account_info
                WHERE EXTRACT(YEAR FROM registration_start_date) = EXTRACT(YEAR FROM CURRENT_DATE)
                GROUP BY month
                """,
                "month",
                monthly_new_adopters,
                offset=-1,
            )
            # 0 = current week, 11 = eleven weeks ago → chart W1 is oldest.
            try:
                cursor.execute(
                    """
                    SELECT
                      (
                        date_trunc('week', CURRENT_DATE)::date
                        - date_trunc('week', registration_start_date)::date
                      ) / 7 as weeks_ago,
                      COUNT(*) as count
                    FROM user_account_info
                    WHERE registration_start_date
                          >= date_trunc('week', CURRENT_DATE) - INTERVAL '11 weeks'
                    GROUP BY 1
                    """
                )
                for row in cursor.fetchall():
                    weeks_ago = int(row["weeks_ago"])
                    idx = 11 - weeks_ago
                    if 0 <= idx < 12:
                        weekly_new_adopters[idx] = int(row["count"] or 0)
            except Exception:
                connection.rollback()
            _fill_buckets(
                cursor,
                connection,
                """
                SELECT EXTRACT(DOW FROM registration_start_date) as dow, COUNT(*) as count
                FROM user_account_info
                WHERE registration_start_date >= CURRENT_DATE - INTERVAL '6 days'
                GROUP BY dow
                """,
                "dow",
                daily_new_adopters,
            )

    return {
        "success": True,
        "source": "postgres-database",
        "activityData": {
            "Monthly": {
                "activeUsers": _cumulative(monthly_new_adopters),
                "newAdopters": monthly_new_adopters,
            },
            "Weekly": {
                "activeUsers": _cumulative(weekly_new_adopters),
                "newAdopters": weekly_new_adopters,
            },
            "Daily": {
                "activeUsers": _cumulative(daily_new_adopters),
                "newAdopters": daily_new_adopters,
            },
        },
    }


@mcp.tool()
async def get_user_activity() -> dict[str, Any]:
    """Fetch user activity (active users and new adopters) for graphs."""
    return fetch_user_activity_from_db()


async def user_activity_api(_: Request) -> JSONResponse:
    try:
        return JSONResponse(fetch_user_activity_from_db())
    except Exception as exc:
        return JSONResponse({"success": False, "message": str(exc)}, status_code=500)


def fetch_system_stats_from_db() -> dict[str, Any]:
    _require_database()

    with psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor) as connection:
        with connection.cursor() as cursor:
            # Registered accounts, not currently-open Spring sessions.
            active_users = _scalar_count(
                cursor,
                connection,
                "SELECT COUNT(*) as count FROM user_account_info",
            )
            calculations = _scalar_count(
                cursor, connection, "SELECT COUNT(*) as count FROM loanapp"
            )
            loans_analyzed = _scalar_count(
                cursor, connection, "SELECT COUNT(*) as count FROM loan"
            )
            top_loan_count = 0
            top_loan_name = "Unknown"
            try:
                cursor.execute(
                    """
                    SELECT loan_type, COUNT(*) as count
                    FROM loan
                    GROUP BY loan_type
                    ORDER BY count DESC
                    LIMIT 1
                    """
                )
                top_loan_row = cursor.fetchone()
                if top_loan_row:
                    top_loan_count = int(top_loan_row["count"] or 0)
                    top_loan_name = top_loan_row["loan_type"] or "Unknown"
            except Exception:
                connection.rollback()

    return {
        "success": True,
        "source": "postgres-database",
        "stats": {
            "activeUsers": active_users,
            "calculations": calculations,
            "loansAnalyzed": loans_analyzed,
            "topLoanCount": top_loan_count,
            "topLoanName": top_loan_name,
        },
    }


@mcp.tool()
async def get_system_stats() -> dict[str, Any]:
    """Fetch high-level system statistics like total active users and loan counts."""
    return fetch_system_stats_from_db()


async def system_stats_api(_: Request) -> JSONResponse:
    try:
        return JSONResponse(fetch_system_stats_from_db())
    except Exception as exc:
        return JSONResponse({"success": False, "message": str(exc)}, status_code=500)


_COUNTRY_META = {
    "USA": {"country": "United States", "iso3": "USA", "isoNumeric": "840"},
    "IND": {"country": "India", "iso3": "IND", "isoNumeric": "356"},
    "CAN": {"country": "Canada", "iso3": "CAN", "isoNumeric": "124"},
    "GBR": {"country": "United Kingdom", "iso3": "GBR", "isoNumeric": "826"},
    "MEX": {"country": "Mexico", "iso3": "MEX", "isoNumeric": "484"},
    "JPN": {"country": "Japan", "iso3": "JPN", "isoNumeric": "392"},
    "CHN": {"country": "China", "iso3": "CHN", "isoNumeric": "156"},
    "AUS": {"country": "Australia", "iso3": "AUS", "isoNumeric": "36"},
    "EUR": {
        "country": "Europe",
        "iso3": "EUR",
        "isoNumeric": None,
        "lng": 10.0,
        "lat": 50.0,
    },
}

_REGION_TO_ISO3 = {
    "usa": "USA",
    "us": "USA",
    "united states": "USA",
    "india": "IND",
    "can": "CAN",
    "canada": "CAN",
    "cad": "CAN",
    "brunswicks": "CAN",
    "uk": "GBR",
    "united kingdom": "GBR",
    "euro": "EUR",
    "europe": "EUR",
    "mex": "MEX",
    "mexico": "MEX",
    "japan": "JPN",
    "china": "CHN",
    "australia": "AUS",
    "aus": "AUS",
    "au": "AUS",
}

_DENOM_TO_ISO3 = {
    "INR": "IND",
    "USD": "USA",
    "CAN$": "CAN",
    "CAD": "CAN",
    "UKPOUND": "GBR",
    "GBP": "GBR",
    "EURO": "EUR",
    "EUR": "EUR",
    "MEXPESO": "MEX",
    "AUD": "AUS",
    "AUS$": "AUS",
    "AU$": "AUS",
}

_AUSTRALIAN_STATES = {
    "new south wales",
    "nsw",
    "victoria",
    "queensland",
    "qld",
    "western australia",
    "south australia",
    "tasmania",
    "tas",
    "australian capital territory",
    "northern territory",
}

_CANADIAN_STATES = {
    "ontario",
    "quebec",
    "british columbia",
    "bc",
    "alberta",
    "manitoba",
    "saskatchewan",
    "nova scotia",
    "new brunswick",
    "newfoundland",
    "brunswicks",
}


def _iso3_for_loan(region: str, state: str, denom: str) -> str | None:
    region_key = (region or "").strip().lower()
    if region_key in _REGION_TO_ISO3:
        return _REGION_TO_ISO3[region_key]
    state_key = (state or "").strip().lower()
    if state_key in _CANADIAN_STATES:
        return "CAN"
    if state_key in _AUSTRALIAN_STATES:
        return "AUS"
    denom_key = (denom or "").upper().replace(" ", "")
    return _DENOM_TO_ISO3.get(denom_key)


def fetch_users_by_country_from_db() -> dict[str, Any]:
    _require_database()

    users: dict[str, set[str]] = defaultdict(set)
    loans: dict[str, int] = defaultdict(int)

    # Caption totals match Quick Looks: registered accounts and all loan rows.
    # Country chips still come from loans that map to a region/denom/state.
    with psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor) as connection:
        with connection.cursor() as cursor:
            total_users = _scalar_count(
                cursor,
                connection,
                "SELECT COUNT(*) as count FROM user_account_info",
            )
            total_loans = _scalar_count(
                cursor, connection, "SELECT COUNT(*) as count FROM loan"
            )
            cursor.execute(
                """
                SELECT region, st, loan_denom, email, loan_id
                FROM loan
                """
            )
            rows = cursor.fetchall()

    for row in rows:
        iso3 = _iso3_for_loan(row.get("region"), row.get("st"), row.get("loan_denom"))
        if not iso3:
            continue
        email = (row.get("email") or "").strip().lower()
        user_key = email or f"loan:{row.get('loan_id')}"
        users[iso3].add(user_key)
        loans[iso3] += 1

    countries = []
    for iso3, user_keys in users.items():
        meta_src = _COUNTRY_META.get(iso3)
        if not meta_src:
            continue
        meta = dict(meta_src)
        meta["userCount"] = len(user_keys)
        meta["loanCount"] = loans[iso3]
        countries.append(meta)

    countries.sort(key=lambda item: item["userCount"], reverse=True)
    return {
        "success": True,
        "source": "postgres-database",
        "totalUsers": total_users,
        "totalLoans": total_loans,
        "countries": countries,
    }


@mcp.tool()
async def get_users_by_country() -> dict[str, Any]:
    """Return unique user counts by country for the marketing global map."""
    return fetch_users_by_country_from_db()


async def users_by_country_api(_: Request) -> JSONResponse:
    try:
        return JSONResponse(fetch_users_by_country_from_db())
    except Exception as exc:
        return JSONResponse({"success": False, "message": str(exc)}, status_code=500)



class APIKeyMiddleware(BaseHTTPMiddleware):
    """Require SERVER_API_KEY on /mcp. Browser REST (/api/...) is CORS-only."""

    async def dispatch(self, request: Request, call_next):
        if request.method == "OPTIONS":
            return await call_next(request)
        path = request.url.path
        if path in ("/", "/health") or path.startswith("/api/"):
            return await call_next(request)
        if not SERVER_API_KEY:
            return await call_next(request)

        api_key = request.headers.get("X-API-Key") or ""
        if not api_key:
            auth_header = request.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                api_key = auth_header[7:].strip()

        if not _api_key_matches(api_key):
            return JSONResponse(
                {"success": False, "message": "Unauthorized: Invalid or missing API key"},
                status_code=401,
            )
        return await call_next(request)


def _api_key_matches(provided: str) -> bool:
    expected = SERVER_API_KEY
    if not provided or not expected:
        return False
    provided_b = provided.encode("utf-8")
    expected_b = expected.encode("utf-8")
    digest = hmac.compare_digest
    if len(provided_b) != len(expected_b):
        digest(expected_b, expected_b)
        return False
    return digest(provided_b, expected_b)


async def health(_: Request) -> JSONResponse:
    database_configured = bool(DATABASE_URL)
    database_host = None
    if database_configured:
        database_host = urlparse(DATABASE_URL).hostname

    return JSONResponse(
        {
            "status": "ok",
            "service": "loan-summary-mcp-api",
            "endpoints": {
                "health": "/health",
                "loan_summary": "/api/loans/summary?email=USER_EMAIL_OR_all",
                "user_activity": "/api/users/activity",
                "system_stats": "/api/system/stats",
                "users_by_country": "/api/users/by-country",
                "mcp": "/mcp",
            },
            "website": LOANCALCULATOR_BASE_URL,
            "databaseConfigured": database_configured,
            "databaseHost": database_host,
        }
    )


async def loan_summary_api(request: Request) -> JSONResponse:
    email = request.query_params.get("email", "").strip()
    if not email:
        return JSONResponse(
            {"success": False, "message": "email query parameter is required"},
            status_code=400,
        )
    try:
        payload = await fetch_loans_summary(email)
        return JSONResponse(payload)
    except ValueError as exc:
        return JSONResponse({"success": False, "message": str(exc)}, status_code=400)
    except httpx.HTTPStatusError as exc:
        return JSONResponse(
            {
                "success": False,
                "message": f"Upstream service error: {exc.response.status_code}",
            },
            status_code=502,
        )
    except Exception as exc:
        return JSONResponse(
            {"success": False, "message": str(exc)},
            status_code=500,
        )


CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ALLOW_ORIGINS",
        "https://www.loaninsight.online,https://loaninsight.online,"
        "https://loan-insight-0c7ad1574458.herokuapp.com,http://localhost:5173",
    ).split(",")
    if origin.strip()
]

mcp_app = mcp.http_app(path="/mcp", transport="streamable-http", stateless_http=True)
app = Starlette(
    routes=[
        Route("/", health),
        Route("/health", health),
        Route("/api/loans/summary", loan_summary_api, methods=["GET"]),
        Route("/api/users/activity", user_activity_api, methods=["GET"]),
        Route("/api/system/stats", system_stats_api, methods=["GET"]),
        Route("/api/users/by-country", users_by_country_api, methods=["GET"]),
        Mount("/", app=mcp_app),
    ],
    middleware=[
        Middleware(
            CORSMiddleware,
            allow_origins=CORS_ORIGINS,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["*", "X-API-Key", "Authorization"],
        ),
        Middleware(APIKeyMiddleware),
    ],
)


if __name__ == "__main__":
    import uvicorn

    port = int(os.environ.get("PORT", "8000"))
    uvicorn.run("server:app", host="0.0.0.0", port=port, reload=False)
