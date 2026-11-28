# Add more crops to crop-advisor-sample

This is a small add-on for your existing Flask repository. It preserves your
current `app.py`, login flow, database, and HTML templates.

## 1. Add the new file

Copy `crop_catalog_extension.py` into the same folder as `app.py`.

## 2. Update app.py

Find the existing `INTER = {...}` dictionary. Immediately AFTER its closing
brace, add:

```python
from crop_catalog_extension import apply_crop_expansion

apply_crop_expansion(CROPS, INTER)
```

Then find the line that creates `STATE_CROPS`. It currently looks like:

```python
STATE_CROPS = {s: random.Random(s).sample(list(CROPS), 7) for s in STATES}
```

Change the `7` to `14` to show up to 14 different crop options per state:

```python
STATE_CROPS = {s: random.Random(s).sample(list(CROPS), 14) for s in STATES}
```

Keep this line AFTER the `apply_crop_expansion(...)` call, so the new crops are
included in the state crop lists.

## 3. Test locally

From the folder containing `app.py`, run:

```bash
pip install -r requirements.txt
python app.py
```

Log in and test the crop recommendation page for several locations and soil /
water combinations.

## What's included

30 additional entries: millets, pulses, vegetables, spices, plantation and
flower crops, plus companion-crop suggestions.

## Important data note

Your existing app labels its yield history and crop values as SAMPLE data.
The added yields and nutrient-removal figures are also indicative demo defaults,
not verified district-level measurements. Crop suitability depends on variety,
sowing date, local rainfall, soil test, spacing and irrigation. Check final
recommendations with your local Krishi Vigyan Kendra (KVK) or agriculture
department before using them on a farm.

## GitHub upload

Commit both the new Python file and the two small edits to `app.py`. Do not
replace your entire repository with this add-on ZIP.
