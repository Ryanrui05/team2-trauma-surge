"""Save every serving view to CSV, as a backup for the demo (e.g. if the Snowflake trial ends).

  python app/export_offline.py offline/
  TRAUMA_OFFLINE_DIR=offline streamlit run app/app.py      (then the app reads these files)

The CSVs are derived aggregates (no raw data) but are still ignored by git (*.csv in .gitignore).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sf  # noqa: E402

VIEWS = ["V_APP_SURGE_CALENDAR", "V_APP_AREA_SUMMARY", "V_APP_WEATHER_EFFECT",
         "V_APP_CORRIDOR_SPEED", "V_APP_DEMAND_VS_SPEED", "V_APP_DAILY_CATCHMENT", "V_APP_RECON",
         "V_APP_HOSPITAL_SCD2"]

out = Path(sys.argv[1] if len(sys.argv) > 1 else "offline")
out.mkdir(parents=True, exist_ok=True)
con = sf.connect()
for v in VIEWS:
    try:
        df, secs = sf.query(con, f"SELECT * FROM TRAUMA.SERVING.{v}")
    except Exception as e:  # e.g. the SCD2 view is not built yet
        print(f"skip {v}: {e}")
        continue
    df.to_csv(out / f"{v.lower()}.csv", index=False)
    print(f"{v:<24}{len(df):>8,} rows  {secs:5.2f}s")
