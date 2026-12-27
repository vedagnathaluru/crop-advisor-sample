# land_data.csv - district-level soil, water and nutrient reference for India

Built 27 December 2026. One row per district, 779 districts across all 36 states and union territories.

Every filled cell traces to a named, public source. Cells that could not be supported from a source are left blank, and the reason is written in `notes`. No value in this file is interpolated, estimated or inferred from neighbouring districts.

## Columns

| Column | Meaning |
|---|---|
| `state`, `district` | District name and state/UT, using the Local Government Directory (LGD) spelling carried by the source layer. |
| `soil` | Short soil label derived mechanically from `soil_type_aesr` (see mapping below). Blank if no source value. These are NBSS&LUP soil-type names, not the app's five-value vocabulary. |
| `soil_app` | The same row expressed in the app's own vocabulary: `Clay`, `Loam`, `Sandy`, `Black`, `Red`, or blank. Use this column for soil-fit scoring; `soil` never equals any of those five values. Mapping rules below. |
| `water` | `high`, `medium` or `low` water availability, derived from the CGWB 2023 stage of groundwater extraction. |
| `N`, `P`, `K` | Dominant Soil Health Card nutrient class for the district: `low`, `medium` or `high` = the class holding the largest share of that district's tested samples. Blank if the district has no recorded samples. |
| `district_lgd_code` | LGD district code from the source layer. Use this as the join key; names change (see the rename list below). |
| `soil_type_aesr` | Verbatim soil type string of the dominant agro-ecological sub-region (AESR) covering the district. |
| `soil_aesr_code` | NBSS&LUP AESR code of that sub-region. |
| `soil_area_share_pct` | Percentage of the district's area inside that dominant sub-region. Below ~55% means the district straddles two or more soil belts; the second belt is named in `notes`. |
| `soil_source`, `soil_year` | Source and year for the soil value. |
| `water_stage_pct` | CGWB stage of groundwater extraction for the district, in percent of annual extractable resource. This is the number `water` was derived from. |
| `water_basis` | The rule used to collapse CGWB's four official categories into three classes. |
| `water_source`, `water_year` | Source and year for the water value. |
| `soil_test_available` | `yes` if the district has at least one Soil Health Card sample record in 2025-26 or 2023-24, `no` if it has none. This is the district-level soil-test information flag. |
| `soil_test_samples` | Total number of nutrient test records behind the N/P/K classes for that district. |
| `n_pct_low`, `n_pct_medium`, `n_pct_high` (and the same triple for P and K) | Percentage of the district's tested samples in each class, so the class call can be checked at a glance. |
| `npk_source`, `npk_year` | Source and year for the N/P/K values. |
| `notes` | The raw numbers behind the row: stage of extraction, sub-region area share, second soil belt, and the reason for any blank. |

## Sources

1. **Water - CGWB, National Compilation on Dynamic Ground Water Resources of India, 2023** (Central Ground Water Board, Ministry of Jal Shakti, Faridabad, September 2023).
   Report PDF: https://cdnbbsr.s3waas.gov.in/s3a70dc40477bc2adceef4d2c90f47eb82/uploads/2023/12/20231206209724415.pdf
   District tables are in Annexure II, "District-wise Ground Water Resources Availability, Utilization and Stage of extraction (as in 2023)", printed pages 138-176 (PDF pages 165-203).
   Values were read from the PDF table layer with column positions taken from the printed table, and every row was checked arithmetically: the printed stage of extraction equals total annual extraction divided by annual extractable resource times 100. All 703 parsed district rows passed that check.
   Classification used (CGWB's own thresholds, collapsed from four categories to three):
   - `high` = stage of extraction <= 70% (CGWB "Safe")
   - `medium` = 70-100% (CGWB "Semi-critical" and "Critical")
   - `low` = above 100% (CGWB "Over-exploited")

2. **Soil - ICAR-NBSS&LUP Agro-Ecological Sub-Regions of India**, `soil_type` attribute.
   Layer: https://livingatlas.esri.in/server1/rest/services/India/Agro_Ecological_Sub_Regions/MapServer/0
   The layer carries the 60 NBSS&LUP agro-ecological sub-regions of India, each with its mapped soil type (for example "Deep Black soils (with shallow and medium Black Soils as inclusion)", "Red and lateritic Soils", "Alluvial-derived Soils (with saline phases)").
   Method: each district polygon was intersected with the sub-region polygons in an equal-area projection (EPSG:7755), and the sub-region covering the largest share of the district's area supplies the soil type. That share is published in `soil_area_share_pct` so the strength of the call is visible. The sub-region boundaries and soil types are the source's; the only computed step is the area-weighted dominance.
   Short-label mapping (applied mechanically to the source string):
   Alluvial-derived Soils (with saline phases) -> Alluvial; Coastal and Deltaic Alluvium derived Soils -> Coastal Alluvial; Red and lateritic Soils -> Red-Lateritic; Red and Yellow Soils -> Red-Yellow; Red loamy Soils -> Red-Loamy; Mixed Red and Black Soils -> Mixed Red-Black; Deep Black soils (...) -> Black-Deep; Shallow Black Soils (...) -> Black-Shallow; Brown Forest and Podzolic Soils -> Brown Forest; Brown and Red Hill Soils -> Brown-Red Hill; Desert (saline) Soils -> Desert; Tarai Soils -> Tarai; Grey Brown Soils -> Grey Brown; Saline and Sodic Soils -> Saline-Sodic; Skeletal Soils -> Skeletal.

3. **N, P, K and soil-test coverage - Soil Health Card district nutrient status.**
   Layer: https://livingatlas.esri.in/server1/rest/services/Soil/Macro_Nutrients_in_Soil/MapServer/0
   Fields used: `per_n_h/m/l`, `per_p_h/m/l`, `per_k_h/m/l` and the matching `val_*` sample counts for 2025-26, falling back to 2023-24 where a district has no 2025-26 records. The 2024-25 fields on the layer are malformed and could not be queried.
   `N`/`P`/`K` = the class with the largest share of samples. The three shares are published alongside, so any district where the call is close can be re-read.

4. **District list and boundaries - the same Soil Health Card layer** (`district_name`, `state_name`, `lgd_district_code`), which carries LGD district codes and district polygons for 779 districts. District boundaries at 0.02 degree generalisation were used for the soil overlay.

## soil_app mapping (source soil type -> app class)

The app's vocabulary is texture/family buckets (Clay, Loam, Sandy, Black, Red). The source gives Indian soil-type names, so the mapping is done on the attribute each name makes explicit, and rows whose belt does not resolve to one bucket are left blank rather than forced.

| Source soil type | soil_app | Basis |
|---|---|---|
| Black-Deep (53), Black-Shallow (38) | Black | Black cotton soils (Vertisols); unambiguous. |
| Red-Lateritic (106), Red-Yellow (76), Red-Loamy (58), Brown-Red Hill (8) | Red | Red soil family. "Loamy" in Red-Loamy is the texture of a red soil, so the family wins. |
| Alluvial (196), Tarai (15) | Loam | Indo-Gangetic alluvium and tarai are dominantly loam to silt loam; the app has no Alluvial class, Loam is the closest fit. |
| Desert (30), Skeletal (1) | Sandy | Desert and skeletal soils are sandy/gravelly and shallow. |
| Mixed Red-Black (91) | blank | The source belt is explicitly mixed; picking Red or Black would be a guess. |
| Brown Forest (46), Grey Brown (12) | blank | Neither family nor texture resolves to one of the five buckets. |
| Coastal Alluvial (44) | blank | Deltaic and coastal alluvium is clay-dominant in some deltas and sandy along parts of the west coast; no single class holds. This is also why no row maps to Clay. |
| Saline-Sodic (5) | blank | Salinity/sodicity is a constraint, not a textural class. |

If the app needs `Clay` to be populated, the only defensible extension is Coastal Alluvial -> Clay (44 rows, mostly Krishna-Godavari and Cauvery deltas plus the Konkan/Kerala coast). It is left blank here because the coastal belt is not uniformly clay.

## Coverage

- 779 rows, 36 states and UTs.
- `soil_app` filled: **581 / 779 (74.6%)** - Red 248, Loam 211, Black 91, Sandy 31. 198 rows blank: Mixed Red-Black 91, Brown Forest 46, Coastal Alluvial 44, Grey Brown 12, Saline-Sodic 5. No row is mapped to `Clay` (see the mapping note).
- `soil` filled: **779 / 779 (100%)**. Every district falls inside at least one NBSS&LUP sub-region. 25 districts have a dominant sub-region covering less than 55% of their area; their second belt is named in `notes`.
- `water` filled: **700 / 779 (89.8%)**. 79 districts have no row in the CGWB 2023 district tables, so water is blank.
- `N`, `P`, `K` filled: **730 / 779 (93.7%)**. 49 districts have no Soil Health Card sample records for 2025-26 or 2023-24, so `soil_test_available` is `no` and the nutrient cells are blank.
- `soil_test_available`: 730 `yes`, 49 `no`.

Water coverage by state, where it is incomplete (districts with a water value / total districts):
Himachal Pradesh 5/12, Uttarakhand 4/13, Manipur 5/16, Arunachal Pradesh 11/27, Assam 27/35, Nagaland 11/17, Mizoram 8/11, Meghalaya 11/12, Puducherry 1/2, Rajasthan 33/41, Maharashtra 34/36, Madhya Pradesh 52/55, Andhra Pradesh 25/26, Jammu and Kashmir 20/22. All other states are complete.

No state or UT is entirely uncovered: every state and UT has at least a soil value, and every state and UT has at least one district with a water value.

## Known gaps and limits

- **CGWB 2023 does not table every district.** For some states the annexure lists only the districts with an assessment unit - Himachal Pradesh (5), Uttarakhand (4), Manipur (5), Arunachal Pradesh (11), Mizoram (8), Nagaland (11), Puducherry (1). Those missing districts are blank rather than filled from the state average. One CGWB row, "Nazul Land" (Delhi), is an assessment unit and not a district, so it is not in the file.
- **Soil is sub-region level, not a district soil survey.** The AESR map is a 1:250,000-scale national overlay; a district that straddles a soil boundary gets the dominant belt only. For a crop advisory, treat `soil` as the district's main soil belt, and read `soil_area_share_pct` and `notes` before treating it as uniform. The 25 districts below 55% share are the ones to treat with most caution.
- **N/P/K are class shares of tested samples, not soil test values.** They describe what share of samples in that district fell in the low/medium/high band; they are not kg/ha recommendations and are not adjusted for sample bias. Districts with very few samples (see `soil_test_samples`) should be read with caution.
- **Water is a pressure indicator, not a volume.** Stage of extraction compares extraction with annual extractable recharge. A district with a large resource and heavy use can read `low` while still having water; a dry district with light use can read `high`. This is the CGWB's own categorisation basis and is the most defensible district-level public measure, but it is not a rainfall or storage figure.
- **District renames.** The CGWB 2023 tables use older names; the file uses the current LGD names. Renames applied (CGWB name -> file name): Konaseema -> Dr BR Ambedkar Konaseema; Karimganj -> Sribhumi; Sibsagar -> Sivasagar; Morigaon -> Marigaon; East/West Champaran -> Purbi/Pashchim Champaran; Kaimur -> Kaimur Bhabua; Purnea -> Purnia; Baloda Bazar -> Balodabazar Bhatapara; Balrampur -> Balrampur Ramanujganj; Dantewada -> Dakshin Bastar Dantewada; Gariaband -> Gariyaband; Janjgir-Champa -> Janjgir Champa; Kabirdham -> Kabeerdham; Kanker -> Uttar Bastar Kanker; Marwahi -> Gaurela Pendra Marwahi; Chirmiri_Bharatpur -> Manendragarh Chirmiri Bharatpur; Sarangarh-Bilairagh -> Sarangarh Bilaigarh; "howki" (wrapped row) -> Mohla Manpur Ambagarh Chouki; "i" (wrapped row) -> Khairagarh Chhuikhadan Gandai; Goa North -> North Goa; Dang -> Dangs; Gurgaon -> Gurugram; Mewat -> Nuh; Ramanagara -> Bengaluru South; Kalburgi -> Kalaburagi; Hoshangabad -> Narmadapuram; Khandwa -> Khandwa East Nimar; Khargone -> Khargone West Nimar; Narsinghpur -> Narsimhapur; Ahmednagar -> Ahilyanagar; Aurangabad -> Chhatrapati Sambhajinagar; Osmanabad -> Dharashiv; Yawatmal -> Yavatmal; Saiha -> Siaha; Balasore -> Baleshwar; Keonjhar -> Kendujhar; Khurda -> Khordha; Subarnapur -> Sonepur; Bolangir -> Balangir; Firozpur -> Ferozepur; Muktsar -> Sri Muktsar Sahib; Sbs Nagar -> S A S Nagar; Dhaulpur -> Dholpur; Chittaurgarh -> Chittorgarh; Jangaon -> Jangoan; Komarambheem Asifabad -> Kumuram Bheem Asifabad; G.B.Nagar -> Gautam Buddha Nagar; Lakhimpur Kheri -> Kheri; Maunath Bhanjan -> Mau; Raibareli -> Rae Bareli; Sant Ravidas Nagar -> Bhadohi; Darjiling -> Darjeeling; Haora -> Howrah; Hugli -> Hooghly; Koch Bihar -> Cooch Behar; N & M Andaman -> North And Middle Andaman; Dadra Nagar Haveli -> Dadra And Nagar Haveli; Srinagar Urban -> Srinagar; Leh -> Leh Ladakh; Lakshadweep -> Lakshadweep District.
  Two of these (Karimganj -> Sribhumi, Ramanagara -> Bengaluru South) rest on the rename plus the fact that the old name has no counterpart in the current list; the CGWB stage value is the district's own.
- **Two Jammu and Kashmir rows, Mirpur and Muzaffarabad**, follow the LGD district list and are Pakistan-administered territory. Their soil value is the sub-region overlay's answer for that polygon and their water is blank, because CGWB tables no district there.
- **2024-25 Soil Health Card data could not be read** from the layer (malformed field names), so `npk_year` is either 2025-26 or 2023-24.
