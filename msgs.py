"""Server-side message templates.

Every user-facing sentence the server generates is returned as a small record:
{"key": "adv_compost", "params": {...}, "text": "English sentence"}.
The browser looks the key up in /static/i18n.js and renders it in the chosen
language; `text` is the English fallback (also used by the PDF export and by
anyone reading the JSON API directly). Keep the keys in step with i18n.js.
"""

EN = {
    # ---- organic / soil-care advice ----
    "adv_compost": "Farmyard manure or compost: about {tonnes} tonnes for {ha} ha, 2-3 weeks before sowing.",
    "adv_bio_legume": "Treat the seed with Rhizobium and PSB biofertiliser.",
    "adv_bio_other": "Apply Azotobacter or Azospirillum and PSB biofertiliser.",
    "adv_heavy_n": "Heavy nitrogen user: grow dhaincha or sunhemp first and plough it in, or add neem cake.",
    "adv_high_p": "High phosphorus need: add PROM or rock-phosphate compost (rock phosphate works best in acidic soil).",
    "adv_high_k": "High potassium need: recycle crop residue as mulch and use potash-mobilising biofertiliser.",
    "adv_acidic": "Soil looks acidic: confirm with a test, then apply agricultural lime.",
    "adv_alkaline": "Soil looks alkaline: confirm with a test, then ask about gypsum.",
    "adv_legume_crop": "{crop} is a legume: its root nodules can add nitrogen to the farm system when properly nodulated.",
    "adv_general_1": "Add well-decomposed farmyard manure or mature compost before planting; mix it into the topsoil.",
    "adv_general_2": "Keep healthy crop residues on the field as mulch where practical; avoid burning them.",
    "adv_general_3": "Consider a locally suitable green-manure crop between main crops and incorporate it before the next sowing.",
    "adv_general_4": "Use vermicompost or government-supported organic inputs only when available and labelled for agricultural use.",
    "adv_general_5": "Use wood ash only in small, locally advised amounts where soil is not already alkaline.",
    "adv_soiltest": "For exact nutrient doses, use a soil-test result or advice from your local Krishi Vigyan Kendra / agriculture officer.",

    # ---- land lookup notes ----
    "ln_building": "Could not check for buildings.",
    "ln_soil": "Live soil service unavailable.",
    "ln_rain": "Rainfall service unavailable.",
    "ln_district": "Filled from the district data file (district average, not this field).",
    "ln_state": "Filled from the state data file (state average, not this field).",
    "ln_typical": "Soil set to {soil}, the common type in this state (not measured here).",

    # ---- rotation ----
    "rn_season": "{crop} is normally a {season} crop, not {slot}.",
    "rn_family": "Follows another {family} crop: nutrients drop and pests build up.",
    "rn_same": "Same crop two seasons in a row.",
    "rn_legume": "Fixes about {n} kg N/ha for the next crop.",
    "rn_fits": "Fits well here.",
    "rn_custom": "{crop} is not in the crop catalogue, so only general rotation checks were applied.",
    "rn_perennial": "{crop} is a long-duration crop, so season fit was not scored.",
    "rn_unknown_family": "No crop-family record for {crop}, so pest and nutrient carry-over was not scored.",
    "tip_add_legume": "Add a legume (Moong, Chickpea, Soybean or Groundnut) to rebuild nitrogen.",
    "tip_n_fall": "Soil nitrogen will fall a lot: add compost or farmyard manure.",
    "tip_custom_unknown": "Some typed crops are outside the catalogue, so the nitrogen estimate covers only catalogue crops.",

    # ---- intercropping ----
    "pr_same": "Same crop twice: competes for the same nutrients and shares pests.",
    "pr_proven": "A proven combination: different root depth and little competition.",
    "pr_legume_a": "{a} adds nitrogen that {b} can use.",
    "pr_legume_b": "{b} adds nitrogen that {a} can use.",
    "pr_family": "Both are {family} crops: they compete for the same nutrients and share diseases.",
    "pr_nitrogen": "Both take a lot of nitrogen, so each will starve the other.",
    "pr_water": "Different water needs: possible, but irrigation must suit both.",
    "pr_neutral": "No strong benefit or conflict. Works with good spacing.",
    "pr_custom": "{crop} is not in the catalogue, so only a general check was possible.",
    "inter_seasons": "These crops belong to different seasons, so they will not be in the field at the same time. Check the overlap.",
    "tip_inter_legume": "Add a legume such as Moong or Soybean to improve this mix.",

    # ---- verdicts and tags ----
    "v_works": "Works well together",
    "v_workable": "Workable with care",
    "v_notrec": "Not recommended",
    "v_healthy": "Healthy rotation",
    "v_acceptable": "Acceptable",
    "v_weak": "Weak rotation",
    "t_high": "Highly suitable",
    "t_mod": "Moderate",
    "t_risky": "Risky",

    # ---- data level ----
    "lv_district": "district",
    "lv_state": "state",
    "lv_heur": "crop-requirement heuristic",

    # ---- weather ----
    "wx_wet": "Good rain expected this week: delay irrigation and watch for waterlogging.",
    "wx_dry": "Dry week ahead: plan irrigation before sowing.",
    "wx_light": "Light rain expected: keep irrigation moderate.",

    # ---- families (used inside other sentences) ----
    "fam_cereal": "cereal",
    "fam_pulse": "pulse",
    "fam_oilseed": "oilseed",
    "fam_fibre": "fibre",
    "fam_sugar": "sugar",
    "fam_tuber": "tuber",
    "fam_vegetable": "vegetable",
    "fam_fruit": "fruit",
    "fam_spice": "spice",
    "fam_plantation": "plantation",
    "fam_fodder": "fodder",
    "fam_flower": "flower",
    "fam_unknown": "unrecorded",
}


def m(key, **params):
    """Build a translatable message record."""
    text = EN.get(key, key)
    try:
        text = text.format(**params)
    except (KeyError, IndexError):
        pass
    return {"key": key, "params": params, "text": text}
