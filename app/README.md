# app/ · Serve (Part D): Streamlit dashboard + Claude over MCP

Both read **only** the platinum serving views in Snowflake `TRAUMA.SERVING`
(`warehouse/09_serving_views.sql`). Those views read the Gold star schema in `TRAUMA.GOLD`. Both sign
in as the read-only role `TRAUMA_READER` (`warehouse/08_reader_role.sql`).

```
GOLD star schema ──► SERVING views (V_APP_*) ──┬──► Streamlit dashboard (app.py)  ── Cloud Run / Streamlit Cloud
                                               └──► MCP server (mcp_server.py)    ── Claude Desktop
```

| File | Job |
|---|---|
| `app.py` | Dashboard: KPI tiles, surge calendar, map, plan-a-shift, approach roads, weather, trend, SCD2, reconciliation |
| `mcp_server.py` | MCP tools: `list_tables`, `describe_table`, `run_query` (read-only), `surge_at`, `reconciliation` |
| `sqlguard.py` | Refuses anything but one SELECT / WITH / SHOW / DESCRIBE (tested in `tests/test_app.py`) |
| `sf.py` | Shared Snowflake connection; settings from env vars / Streamlit secrets |
| `make_keypair.py` | Makes the RSA key pair for the service user |
| `export_offline.py` | Saves the serving views to CSV as a demo backup |
| `Dockerfile` | Container for Cloud Run |

## 1 · One-time Snowflake setup (C or D, about 10 minutes)

1. `python app/make_keypair.py`. This writes `rsa_key.p8` (private: never commit it, never show it on screen) and prints an `ALTER USER … RSA_PUBLIC_KEY` line.
2. In Snowsight, run `warehouse/08_reader_role.sql` as ACCOUNTADMIN, using the public key from step 1.
3. Run `warehouse/09_serving_views.sql`. If a view fails with *invalid identifier*, run `DESCRIBE TABLE` on that Gold table and fix the column name in **PART 1 (adapters)** only. Every other view reads the adapters.
4. The last query in 09 should show 12,936 / 77 / … / 840 / 168 / … / 1 rows.

Why key-pair: Snowflake is phasing out password-only sign-in (human users need MFA), so a deployed app
needs a `TYPE = SERVICE` user with a key. For a quick local test, `SF_AUTHENTICATOR=externalbrowser`
with your own user also works.

## 2 · Run the dashboard locally

```bash
python -m venv .venv && .venv/Scripts/activate          # macOS/Linux: source .venv/bin/activate
pip install -r app/requirements.txt
cp app/.streamlit/secrets.toml.example app/.streamlit/secrets.toml   # fill in; it is git-ignored
cd app && streamlit run app.py
```

Or set env vars instead of the secrets file: `SF_ACCOUNT`, `SF_USER=TRAUMA_APP`, `SF_PRIVATE_KEY_PATH=…/rsa_key.p8`.
`SF_ACCOUNT` is the account identifier from Snowsight → your name → *Connect a tool* (e.g. `orgname-accountname`).

## 3 · Deploy it in the cloud (pick one)

**Streamlit Community Cloud (fastest, free).** Needs the repo public or connected to your GitHub.
New app → repo `Ryanrui05/team2-trauma-surge`, file `app/app.py` → *Advanced settings → Secrets*: paste
the contents of `secrets.toml` → Deploy.

**Cloud Run (uses Docker + Cloud Run, both course tools).**
```bash
gcloud services enable run.googleapis.com secretmanager.googleapis.com cloudbuild.googleapis.com
gcloud secrets create trauma-app-key --data-file=rsa_key.p8
PROJECT_NUMBER=$(gcloud projects describe team2-trauma-surge-rl --format='value(projectNumber)')
gcloud secrets add-iam-policy-binding trauma-app-key \
  --member=serviceAccount:$PROJECT_NUMBER-compute@developer.gserviceaccount.com \
  --role=roles/secretmanager.secretAccessor
gcloud run deploy trauma-dashboard --source app --region us-central1 --allow-unauthenticated \
  --memory 1Gi --min-instances 0 --max-instances 1 \
  --set-secrets SF_PRIVATE_KEY=trauma-app-key:latest \
  --set-env-vars SF_ACCOUNT=<account>,SF_USER=TRAUMA_APP
```
`--min-instances 0` means no traffic costs nothing. Delete the service after grading:
`gcloud run services delete trauma-dashboard --region us-central1`.

## 4 · Claude over MCP (Claude Desktop)

```bash
pip install -r app/requirements.txt          # includes the mcp package
```
Claude Desktop → Settings → Developer → *Edit Config* (`claude_desktop_config.json`). Add the block below
with **your** paths, then restart Claude Desktop. The key path stays on your machine; never commit this file.

```json
{
  "mcpServers": {
    "trauma-surge": {
      "command": "C:\\path\\to\\team2-trauma-surge\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\team2-trauma-surge\\app\\mcp_server.py"],
      "env": {
        "SF_ACCOUNT": "<account>",
        "SF_USER": "TRAUMA_APP",
        "SF_PRIVATE_KEY_PATH": "C:\\path\\to\\rsa_key.p8"
      }
    }
  }
}
```

Test it without Claude: `mcp dev app/mcp_server.py` opens the MCP Inspector in the browser.

**Demo questions (E8):**
- "Which catchment areas surge most at Saturday 11 PM, and how fast is 55th St then?" (uses `surge_at`)
- "Compare violent incidents in South Shore in July 2025 with July 2024." (Claude writes SQL against GOLD)
- "Do the warehouse totals reconcile with Databricks?" (`reconciliation`)
- "Try to drop a table." The guard refuses it. Showing that the server is read-only makes a good demo moment.

## 5 · Demo backup (if Snowflake is down or the trial ends)

```bash
python app/export_offline.py offline/
TRAUMA_OFFLINE_DIR=offline streamlit run app/app.py     # the caption then says "offline CSV copy"
```
Make the backup the day before you record. Always present the live version when you can.

## Secrets checklist

- `rsa_key.p8`, `.streamlit/secrets.toml` and `.env` are git-ignored (`app/.gitignore`).
- No account name, key or password in code, slides, or the recording. Close the secrets file before screen-sharing.
