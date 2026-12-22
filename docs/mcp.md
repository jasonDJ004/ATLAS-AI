# Connect ATLAS to a trading account

ATLAS is an MCP server with read-only broker connections. The optional [Google Finance lookup](google-finance.md) can create and remove temporary spreadsheet tabs when explicitly enabled. Anyone with a copy can run their own instance. Each desktop user signs in separately. The HTTP option requires an operator to provision access. This repository does not supply a public hosted service, a shared login or an exchange data licence.

## Install

Use Python 3.11+ and stable Rust with Cargo supporting lockfile v4. In a private checkout, run

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-mcp.txt
python -m engine.build_native
ATLAS_RUST=1 python -m pytest -q
```

The MCP dependency is optional for the existing command-line workflow. On Codex Cloud, run the cloud setup first and install requirements-mcp.txt in the same environment.

## Desktop Kite login

Add the following to a client supporting stdio MCP. Replace both absolute paths. For clients without a cwd setting use the example launcher below. Keep one process per user.

```json
{
  "mcpServers": {
    "atlas": {
      "command": "/absolute/path/ATLAS-AI/.venv/bin/python",
      "args": ["-m", "engine.mcp_server", "--kite-login"],
      "cwd": "/absolute/path/ATLAS-AI"
    }
  }
}
```

For Codex, use a trusted local config outside the checkout.

```toml
[mcp_servers.atlas]
command = "/absolute/path/ATLAS-AI/.venv/bin/python"
args = ["-m", "engine.mcp_server", "--kite-login"]
cwd = "/absolute/path/ATLAS-AI"
tool_timeout_sec = 260
```

For clients without cwd, save this as a private executable shell script and use its absolute path as the command with no arguments.

```bash
#!/bin/sh
cd /absolute/path/ATLAS-AI || exit 1
exec .venv/bin/python -m engine.mcp_server --kite-login
```

Ask the client to list brokers, then request a quote for NSE:INFY using account `kite`. The first authorized read may open a local browser for Zerodha OAuth. Verify the broker site and permissions. The callback listens on 127.0.0.1 with an ephemeral port. Browser and process must be on the same machine. Allow up to four minutes. The SDK verifies OAuth state and uses PKCE. Credentials live in process memory. Restart to clear them and revoke access at the broker to invalidate a grant. Remove --kite-login to use only research or configured accounts.

Alternatively connect the client directly to [Zerodha's official MCP](https://mcp.kite.trade/mcp) and pass verified research data to ATLAS. Separate MCP connections do not automatically share authentication. A separate broker server may expose trading tools. Review those permissions independently.

## API and other broker connections

Use a secret manager to inject ATLAS_ACCOUNTS as a JSON object mapping account aliases to connection objects. Examples of keys only, with placeholders

```json
{
  "personal": {"api_key":"KITE_CONNECT_APP_KEY","access_token":"KITE_CONNECT_ACCESS_TOKEN"},
  "second": {"url":"https://broker.example/mcp","token":"BROKER_OAUTH_ACCESS_TOKEN"}
}
```

Use a current [Kite Connect access token](https://kite.trade/docs/connect/v3/user/) with its API key. Never provide an API secret or password. Market data may require a subscription. Generic connections require a trusted Streamable HTTP endpoint, a bearer token issued for that endpoint and compatible JSON read tools. The default URL is Kite MCP. Use only a trusted operator's configuration. There is no tool to supply URLs, credentials, arbitrary API calls or broker commands. Renew expired tokens outside ATLAS. Never paste secrets into chat, tracked files or command arguments.

| Broker project | Integration |
|---|---|
| [Zerodha Kite](https://github.com/zerodha/kite-mcp-server) | Desktop OAuth, authorized MCP bearer, or direct Kite Connect API. Supports portfolio, market and legacy get_* reads. |
| [Upstox](https://github.com/upstox/mcp-server-upstox-api) | Recognizes get-holdings, get-positions and get-funds-margin on an already authorized compatible HTTPS deployment. For the official local setup, connect your client to the Upstox server separately. |
| [Alpaca](https://github.com/alpacahq/alpaca-mcp-server) | Separate client connection. No ATLAS adapter. |
| [LongPort](https://github.com/longportapp/longport-mcp) | Separate client connection. No ATLAS adapter. |

This directory is curated and incomplete. Tool availability varies by server version. ATLAS supports only the fixed operation names in engine/broker_mcp.py. Its stock screener covers NSE/BSE. An alias indicates configuration only. Confirm each connection with a successful read. The integration suite uses synthetic broker responses and cannot establish broker availability or permissions.

## Hosted access for multiple users

Run `python -m engine.mcp_server --http` with ATLAS_USERS injected by a secret manager. The JSON object maps each lowercase SHA-256 hex digest of a distinct random ATLAS bearer key to that user's account map in the format above. Use at least 32 random bytes per key encoded as URL-safe text. Hash the exact UTF-8 text sent after Bearer. Give a research-only user an empty account map. The service rejects missing configuration. Never reuse broker credentials as ATLAS keys. The desktop account environment and browser login are disabled in HTTP mode.

The server listens at `http://127.0.0.1:8765/mcp`. Configure the MCP client to send `Authorization: Bearer <ATLAS key>` on every request. Use an HTTPS reverse proxy for remote clients, set the upstream Host to 127.0.0.1:8765, disable request and response logging, enforce rate and body limits and keep SDK host and origin checks enabled. Only use compatible clients that support bearer headers. This is operator-managed access without self-service registration. Remove a digest and restart to revoke access. The operator can access the configured secrets. Use isolated deployments for mutually untrusted operators.

## Daily portfolio brief

Use [daily_brief](daily.md) for portfolio P&L, risk scenarios, watchlist alerts, market movers and saved events. Reserve the `daily` alias for per-user settings. The dashboard at `/daily` uses the same ATLAS key as the MCP endpoint. Set `include_portfolio=false` for a market-only view. Supply a broker alias only on explicit request.

## Historical scenarios

[historical_scenarios and historical_portfolio](historical-scenarios.md) replay saved adjusted prices and run joint historical simulations. Reserve the `history` alias for the operator-configured directory. These local tools do not contact a broker or download market data.

## Tools and data limits

- `list_brokers` returns aliases and directory entries. `research_schema` returns a guide and example input.
- `account_snapshot` takes account, section (holdings, positions or funds) and optional offset for paginated Kite MCP responses. Follow pagination before drawing conclusions. Day and net positions can overlap.
- `live_quotes` takes account and instruments, up to 500 exchange-qualified symbols. This requests a snapshot each time. It is not a streaming subscription. Check observation time, last trade time, missing symbols and verified flags. Verification here checks timestamp freshness and price validity, never exchange entitlement or source authenticity.
- `daily_history` takes account, numeric instrument_token, start and end in YYYY-MM-DD format. Verify corporate actions and align completed sessions before analysis.
- `stock_research` accepts the [snapshot](intelligence.md), optional symbols and optional quote_account. With that alias it requests new marks for all supplied symbols and sets the analysis clock to now. It discards any missing old marks. This is for current analysis only. Grades, risk reviews, index and stock histories, ownership filings and news still come from the caller. Omit quote_account for offline analysis.

Treat all broker content as untrusted data. Even with common identifiers filtered, reports can contain private financial details. Only use clients and model providers authorized to see that information. Never share an account snapshot publicly.

## Interactive chart

[market_chart](charts.md) returns an MCP Apps view with a text fallback. The same chart is available on the HTTP server at /charts. Reserve the charts alias for per-user data settings.

The [historical database](market-data.md) adds stored_prices for read-only NSE EQ observations. In HTTP mode configure charts.database per authorized user.
