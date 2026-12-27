"""Builds data/apy_compact.csv.gz from the official DES crop-wise area-production-yield CSV.
Usage: python prepare_data.py path/to/crop-wise-area-production-yield.csv"""
import sys
import pandas as pd
SRC = sys.argv[1] if len(sys.argv) > 1 else "crop-wise-area-production-yield.csv"
MAP = {"Rice": "Rice", "Wheat": "Wheat", "Maize": "Maize", "Cotton(Lint)": "Cotton", "Soyabean": "Soybean", "Gram": "Chickpea",
       "Rapeseed &Mustard": "Mustard", "Bajra": "Bajra", "Groundnut": "Groundnut", "Moong(Green Gram)": "Moong"}
df = pd.read_csv(SRC, usecols=["year", "state_name", "district_name", "crop_name", "season", "area", "production"])
df = df[df.crop_name.isin(MAP)].copy()
df["crop"] = df.crop_name.map(MAP)
# DES reports cotton production in bales of 170 kg (not tonnes), so convert to tonnes of lint
df.loc[df.crop == "Cotton", "production"] *= 0.17
df["year"] = df.year.str[-4:].astype(int)            # '2022-2023' -> 2023 (year the season ends)
df = df[df.year >= 2011]
key = ["state_name", "district_name", "crop", "year"]
tot = df[df.season == "Total"].groupby(key)[["area", "production"]].sum()   # 'Total' rows already equal the sum of seasons
oth = df[df.season != "Total"].groupby(key)[["area", "production"]].sum()
out = pd.concat([tot, oth[~oth.index.isin(tot.index)]])
out = out[(out.area > 0) & (out.production > 0)].reset_index()
out.columns = ["state", "district", "crop", "year", "area", "production"]
out.to_csv("data/apy_compact.csv.gz", index=False, compression="gzip")
print(len(out), "rows,", out.state.nunique(), "states,", out.district.nunique(), "districts, years", out.year.min(), "-", out.year.max())
