"""Builds data/yields.csv.gz (small, ships with the app) from the full district-wise APY CSV.
Run:  python prepare_data.py path/to/crop-wise-area-production-yield.csv
Needs pandas (only for this step, not on Render)."""
import sys
import pandas as pd

CROPS = {"Rice": "Rice", "Wheat": "Wheat", "Maize": "Maize", "Cotton(Lint)": "Cotton", "Soyabean": "Soybean",
         "Gram": "Chickpea", "Rapeseed &Mustard": "Mustard", "Bajra": "Bajra", "Groundnut": "Groundnut",
         "Moong(Green Gram)": "Moong"}          # dataset name -> name used in the app

src = sys.argv[1] if len(sys.argv) > 1 else "crop-wise-area-production-yield.csv"
df = pd.read_csv(src)
df = df[df["crop_name"].isin(CROPS) & (df["season"].str.lower() != "total")].copy()   # 'Total' rows would double count
df = df.dropna(subset=["area", "production"])
df["year"] = df["year"].astype(str).str[:4].astype(int)                                # "2022-2023" -> 2022
df["crop"] = df["crop_name"].map(CROPS)
out = (df.groupby(["state_name", "district_name", "crop", "year"], as_index=False)[["area", "production"]].sum()
         .rename(columns={"state_name": "state", "district_name": "district"}))
out = out[(out["area"] > 0) & (out["production"] > 0)]
out["area"], out["production"] = out["area"].round(2), out["production"].round(2)
out.to_csv("data/yields.csv.gz", index=False, compression="gzip")
print(len(out), "rows saved;", out["year"].min(), "to", out["year"].max())
