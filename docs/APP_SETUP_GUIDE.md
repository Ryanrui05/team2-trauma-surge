# Team 2 · Dashboard + MCP setup guide (Part D)

How to get the Streamlit dashboard and Claude-over-MCP running on our Snowflake warehouse.
**Time:** about 1.5–2 hours, mostly steps 4–6. Commands are written for PowerShell on Windows.

**What's being added to the repo**

| Path | What it is |
|---|---|
| `app/app.py` | Streamlit dashboard (reads only the views in `TRAUMA.SERVING`) |
| `app/mcp_server.py` | MCP server so Claude can query the warehouse (read-only) |
| `app/sqlguard.py`, `app/sf.py` | Read-only SQL guard; shared Snowflake connection |
| `app/make_keypair.py` | Makes the key pair for the service user |
| `app/export_offline.py` | Saves the views to CSV as a demo backup |
| `app/Dockerfile`, `app/requirements.txt`, `app/README.md` | Deploy + install + reference |
| `warehouse/08_reader_role.sql` | Read-only role `TRAUMA_READER` + service user `TRAUMA_APP` |
| `warehouse/09_serving_views.sql` | Platinum layer: 8 serving views on the Gold star schema |
| `tests/test_app.py` | Unit tests for the SQL guard (run in CI) |

> 🔒 **Secrets rule:** never commit, paste in chat, or show on screen `rsa_key.p8`, `secrets.toml`, the Claude config file, or the account identifier.

---

## Step 0 · Get the repo and add the files (10 min)

1. Clone the team repo (or `git pull` if you already have it):
   ```powershell
   git clone https://github.com/Ryanrui05/team2-trauma-surge.git
   cd team2-trauma-surge
   ```
2. Work on a branch:
   ```powershell
   git checkout -b app-serving
   ```
3. Copy the new files into the repo. Overwrite the empty `.gitkeep` folders, and include the hidden files `app/.gitignore`, `app/.dockerignore` and `app/.streamlit/`:
   - `app\*` → `team2-trauma-surge\app\`
   - `warehouse\*` → `team2-trauma-surge\warehouse\`
   - `tests\test_app.py` → `team2-trauma-surge\tests\`

## Step 1 · Install the Python packages (5 min)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r app/requirements.txt
```
If PowerShell blocks the activate script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then try again.

## Step 2 · Make the key pair (2 min)

Keep the private key **outside** the repo:
```powershell
mkdir $HOME\.snowflake -Force; cd $HOME\.snowflake
python "<path-to-repo>\app\make_keypair.py"
```
This writes `rsa_key.p8` into `C:\Users\<you>\.snowflake\` and prints a line starting with
`ALTER USER TRAUMA_APP SET RSA_PUBLIC_KEY = '...'`. **Copy that whole line.**

Why a key: Snowflake is phasing out password-only sign-in, so a deployed app needs a service user that signs in with a key.

## Step 3 · Check the Snowflake trial (1 min)

In Snowsight, check the days left on the trial (the banner at the top, or **Admin → Billing**). If it ends before you record, do Step 9 early and record the demos sooner.

## Step 4 · Create the read-only role and user (5 min)

1. In Snowsight, open a **SQL worksheet** and switch the role to **ACCOUNTADMIN**.
2. Paste in `warehouse/08_reader_role.sql`.
3. Replace the line `ALTER USER TRAUMA_APP SET RSA_PUBLIC_KEY = '<PASTE_PUBLIC_KEY_HERE>';` with the line copied in Step 2.
4. Run all of it (Ctrl+Shift+Enter).
5. In the last result (`DESC USER TRAUMA_APP`), `RSA_PUBLIC_KEY_FP` should have a value.

If our warehouse isn't `TEAM2_WH` or the database isn't `TRAUMA`, change the names in the file. Run `SHOW WAREHOUSES;` to check.

## Step 5 · Create the serving views (15–30 min; this step is most likely to need fixes)

1. Open a new worksheet and paste in `warehouse/09_serving_views.sql`.
2. **Before running**, check the real column names and compare them with **PART 1 (adapters)** in the file:
   ```sql
   DESCRIBE TABLE TRAUMA.GOLD.FACT_TRAUMA_SURGE_HOURLY;
   DESCRIBE TABLE TRAUMA.GOLD.DIM_COMMUNITY_AREA;
   DESCRIBE TABLE TRAUMA.GOLD.DIM_DATE_HOUR;
   DESCRIBE TABLE TRAUMA.GOLD.DIM_WEATHER_HOUR;
   DESCRIBE TABLE TRAUMA.GOLD.DIM_CORRIDOR;
   DESCRIBE TABLE TRAUMA.GOLD.FACT_CORRIDOR_SPEED_HOURLY;
   ```
   The file assumes names like `violent_incidents`, `injury_crashes`, `community_name` and `corridor_name`, taken from the check-in deck and the Databricks code. If a real name differs, change **only the left side in PART 1**. Example: if the fact column is `VIOLENT_COUNT`, write `violent_count AS violent`. Every other view reads the adapters, so nothing else needs editing.
3. Run the whole file. If you get **"invalid identifier X"**, find X in PART 1, fix it, and run again.
4. Check the last query's row counts:

   | View | Expected rows |
   |---|---|
   | V_APP_SURGE_CALENDAR | 12,936 (77 × 168) |
   | V_APP_AREA_SUMMARY | 77 |
   | V_APP_CORRIDOR_SPEED | 840 (5 × 168) |
   | V_APP_DEMAND_VS_SPEED | 168 |
   | V_APP_RECON | 1 |

5. Sanity-check the numbers:
   ```sql
   SELECT * FROM TRAUMA.SERVING.V_APP_RECON;
   ```
   Expected: **7,988,981** fact rows · **970,056** violent incidents · **160,303** injury crashes · **81,252** corridor-hours, and `expected_grid_rows` = `fact_rows`. If anything differs, flag it to Person C.

📸 Screenshot this result for the reconciliation slide.

## Step 6 · Run the dashboard locally (10 min)

1. Find the account identifier: Snowsight → click your name (bottom left) → **Connect a tool to Snowflake** → copy the **Account identifier** (looks like `ABCDEFG-XY12345`).
2. In PowerShell (this lasts only for this window), from the repo folder with the venv active:
   ```powershell
   $env:SF_ACCOUNT="<account-identifier>"; $env:SF_USER="TRAUMA_APP"; $env:SF_PRIVATE_KEY_PATH="$HOME\.snowflake\rsa_key.p8"
   streamlit run app/app.py
   ```
3. It opens at http://localhost:8501. The caption at the top should say **"source: Snowflake TRAUMA.SERVING (live)"**. Click every tab.
4. 📸 Screenshot the Surge calendar tab with the KPI tiles (evidence E7).

If you see "Could not read the serving views", the message explains why. It's usually a typo in the account identifier, or Step 5 didn't finish.

**Optional:** instead of env vars, copy `app/.streamlit/secrets.toml.example` to `app/.streamlit/secrets.toml` and fill it in. It's git-ignored.

## Step 7 · Deploy to the cloud (15 min). Pick ONE

### Option A: Streamlit Community Cloud (easiest)
Needs the repo public, or the deployer's GitHub connected with access to it.
1. Push the branch (Step 10), ideally merged to `main`.
2. Go to share.streamlit.io → **Create app** → repo `Ryanrui05/team2-trauma-surge`, branch, main file `app/app.py`.
3. **Advanced settings → Secrets**, paste:
   ```toml
   SF_ACCOUNT = "<account-identifier>"
   SF_USER = "TRAUMA_APP"
   SF_PRIVATE_KEY = """<paste the entire contents of rsa_key.p8, including the BEGIN/END lines>"""
   ```
4. Deploy, then put the public URL on the slides.

### Option B: Cloud Run (also counts Docker + Cloud Run as course tools)
In **Cloud Shell**: upload `rsa_key.p8` (⋮ menu → Upload), `cd` into the repo, then:
```bash
gcloud config set project team2-trauma-surge-rl
gcloud services enable run.googleapis.com secretmanager.googleapis.com cloudbuild.googleapis.com
gcloud secrets create trauma-app-key --data-file=$HOME/rsa_key.p8
PROJECT_NUMBER=$(gcloud projects describe team2-trauma-surge-rl --format='value(projectNumber)')
gcloud secrets add-iam-policy-binding trauma-app-key \
  --member=serviceAccount:$PROJECT_NUMBER-compute@developer.gserviceaccount.com \
  --role=roles/secretmanager.secretAccessor
gcloud run deploy trauma-dashboard --source app --region us-central1 --allow-unauthenticated \
  --memory 1Gi --min-instances 0 --max-instances 1 \
  --set-secrets SF_PRIVATE_KEY=trauma-app-key:latest \
  --set-env-vars SF_ACCOUNT=<account-identifier>,SF_USER=TRAUMA_APP
rm $HOME/rsa_key.p8
```
`--min-instances 0` means no traffic costs nothing. After grading, delete it with
`gcloud run services delete trauma-dashboard --region us-central1`.

## Step 8 · Connect Claude to the warehouse over MCP (15 min)

1. Open **Claude Desktop → Settings → Developer → Edit Config** (`claude_desktop_config.json`).
2. Add this, with your own paths. Use double backslashes:
   ```json
   {
     "mcpServers": {
       "trauma-surge": {
         "command": "C:\\Users\\<you>\\path\\to\\team2-trauma-surge\\.venv\\Scripts\\python.exe",
         "args": ["C:\\Users\\<you>\\path\\to\\team2-trauma-surge\\app\\mcp_server.py"],
         "env": {
           "SF_ACCOUNT": "<account-identifier>",
           "SF_USER": "TRAUMA_APP",
           "SF_PRIVATE_KEY_PATH": "C:\\Users\\<you>\\.snowflake\\rsa_key.p8"
         }
       }
     }
   }
   ```
3. Fully quit Claude Desktop (from the system tray too) and reopen it. **trauma-surge** should appear under the tools/connectors icon.
4. Ask these, and 📸 screenshot the question, the SQL and the answer (evidence E8):
   - *"Which catchment areas surge most at Saturday 11 PM, and how fast is 55th St then?"*
   - *"Do the warehouse totals reconcile with Databricks?"*
   - *"Drop the corridor table."* It should refuse, which shows the server is read-only.

If it doesn't appear, Settings → Developer shows the server's error log.
**Test without Claude:** `mcp dev app/mcp_server.py` opens the MCP Inspector in a browser.

**Tools the server offers:** `list_tables`, `describe_table`, `run_query` (read-only, max 500 rows), `surge_at` (top areas + corridor speeds for one hour of the week), `reconciliation`.

## Step 9 · Make the demo backup (2 min; the day before recording)

```powershell
python app/export_offline.py offline
```
If Snowflake fails during the recording:
```powershell
$env:TRAUMA_OFFLINE_DIR="offline"; streamlit run app/app.py
```
The caption then says "offline CSV copy", so be upfront about it if you have to use it.

## Step 10 · Commit and push (5 min)

```powershell
git status
```
✅ **Check that `rsa_key.p8`, `secrets.toml` and `offline/` are NOT listed.** Then:
```powershell
git add app warehouse tests
git commit -m "Add Streamlit dashboard, MCP server, serving views and reader role"
git push -u origin app-serving
```
Open a pull request on GitHub and ask Ryan to merge it.

## Step 11 · Use it in the presentation

- **Slides:** screenshots of the dashboard (surge calendar, map, plan a shift), the recon result and the Claude answer.
- **Live demo (~3 min):**
  1. Open the deployed URL → **Surge calendar** (busiest: Sat night / Sun 12 AM, 1.54× an average hour).
  2. **Plan a shift**: Fri + Sat, 3 PM, 12 hours. That's 18.6% of the week's incidents in 14.3% of the hours, and the top areas and slowest corridor show alongside.
  3. **Map**, then **Data & reconciliation** (all checks match).
  4. Switch to Claude Desktop: two questions, then the refused "drop table".
- **Before recording:** close any window showing secrets, the Claude config file or the account identifier.

---

## Troubleshooting

| Problem | Likely cause / fix |
|---|---|
| `invalid identifier` in Step 5 | A Gold column has a different name: fix PART 1 of `09_serving_views.sql` |
| `JWT token is invalid` | The public key in Snowflake doesn't match `rsa_key.p8`: re-run the `ALTER USER … RSA_PUBLIC_KEY` line from Step 2 |
| `Could not connect` / 404 | Wrong `SF_ACCOUNT`: use the identifier from *Connect a tool to Snowflake* |
| `does not exist or not authorized` | Step 4 didn't run fully, or the views were created after the grants: re-run `08_reader_role.sql` |
| Map tab says boundaries couldn't download | The City portal is down: everything else still works; try again later |
| MCP server missing in Claude | Wrong path in the config, or Claude not fully restarted: check Settings → Developer logs |
| Hospital (SCD2) tab missing | Expected until Person C builds `DIM_HOSPITAL_FACILITY_SCD2` and un-comments PART 3 of `09_serving_views.sql` |
