"""
Crop catalogue expansion for crop-advisor-sample.

Import this module from app.py AFTER the existing CROPS and INTER dictionaries
have been defined. Values are indicative demo defaults, not farm-specific
agronomic recommendations. Validate local variety, sowing window and yield
figures with the nearest Krishi Vigyan Kendra / Department of Agriculture.
"""

# Tuple format matches the existing app:
# (season, indicative base yield t/ha, water need, suitable soils,
#  indicative N-P-K removal kg/ha, is_legume)
EXTRA_CROPS = {
    "Ragi": ("Kharif", 1.8, "low", ["Red", "Loam", "Sandy"], (40, 20, 20), False),
    "Foxtail Millet": ("Kharif", 1.2, "low", ["Red", "Sandy", "Loam"], (40, 20, 20), False),
    "Little Millet": ("Kharif", 1.0, "low", ["Red", "Sandy", "Loam"], (30, 20, 20), False),
    "Kodo Millet": ("Kharif", 1.1, "low", ["Red", "Black", "Loam"], (35, 20, 20), False),
    "Barnyard Millet": ("Kharif", 1.0, "low", ["Red", "Sandy"], (30, 15, 15), False),
    "Proso Millet": ("Kharif", 1.0, "low", ["Sandy", "Loam"], (30, 15, 15), False),
    "Horse Gram": ("Kharif", 0.7, "low", ["Red", "Sandy", "Loam"], (20, 15, 15), True),
    "Cowpea": ("Kharif", 0.9, "low", ["Red", "Sandy", "Loam"], (25, 20, 20), True),
    "Black Gram": ("Kharif", 0.7, "low", ["Black", "Loam", "Sandy"], (20, 15, 15), True),
    "Field Bean": ("Kharif", 0.8, "medium", ["Red", "Loam", "Black"], (25, 20, 20), True),
    "Lentil": ("Rabi", 0.9, "low", ["Loam", "Sandy", "Black"], (20, 15, 15), True),
    "Peas": ("Rabi", 5.0, "medium", ["Loam", "Clay"], (35, 20, 25), True),
    "Onion": ("Rabi", 18.0, "medium", ["Loam", "Sandy"], (70, 30, 50), False),
    "Tomato": ("Rabi", 25.0, "medium", ["Loam", "Red"], (100, 40, 80), False),
    "Chilli": ("Kharif", 1.5, "medium", ["Red", "Black", "Loam"], (60, 30, 40), False),
    "Brinjal": ("Kharif", 20.0, "medium", ["Loam", "Red", "Sandy"], (100, 50, 50), False),
    "Okra": ("Kharif", 8.0, "medium", ["Loam", "Sandy", "Red"], (60, 30, 40), False),
    "Cabbage": ("Rabi", 25.0, "medium", ["Loam", "Clay"], (100, 50, 60), False),
    "Cauliflower": ("Rabi", 18.0, "medium", ["Loam", "Clay"], (100, 50, 60), False),
    "Carrot": ("Rabi", 20.0, "medium", ["Sandy", "Loam"], (60, 30, 50), False),
    "Coriander": ("Rabi", 1.0, "low", ["Loam", "Sandy"], (30, 20, 20), False),
    "Turmeric": ("Kharif", 5.0, "high", ["Red", "Loam"], (100, 40, 100), False),
    "Ginger": ("Kharif", 6.0, "high", ["Red", "Loam"], (75, 50, 50), False),
    "Garlic": ("Rabi", 6.0, "medium", ["Loam", "Sandy"], (60, 30, 50), False),
    "Sugarcane": ("Annual", 70.0, "high", ["Loam", "Black", "Clay"], (150, 60, 120), False),
    "Castor": ("Kharif", 1.2, "low", ["Red", "Black", "Sandy"], (40, 20, 20), False),
    "Safflower": ("Rabi", 0.9, "low", ["Black", "Loam"], (40, 20, 20), False),
    "Papaya": ("Annual", 35.0, "high", ["Loam", "Red"], (120, 50, 120), False),
    "Banana": ("Annual", 35.0, "high", ["Loam", "Clay"], (180, 60, 250), False),
    "Marigold": ("Kharif", 8.0, "medium", ["Loam", "Red"], (60, 30, 40), False),
}

# Additions are directional companion-crop ideas, not guaranteed compatible
# in every variety, spacing, season or irrigation system.
EXTRA_INTERCROPS = {
    "Ragi": ["Pigeon Pea", "Cowpea", "Field Bean"],
    "Foxtail Millet": ["Pigeon Pea", "Cowpea"],
    "Little Millet": ["Horse Gram", "Pigeon Pea"],
    "Kodo Millet": ["Pigeon Pea", "Black Gram"],
    "Barnyard Millet": ["Cowpea", "Horse Gram"],
    "Proso Millet": ["Pigeon Pea", "Cowpea"],
    "Horse Gram": ["Ragi", "Castor"],
    "Cowpea": ["Maize", "Ragi", "Sugarcane"],
    "Black Gram": ["Maize", "Cotton", "Sorghum"],
    "Field Bean": ["Maize", "Ragi", "Sugarcane"],
    "Lentil": ["Wheat", "Mustard"],
    "Peas": ["Mustard", "Coriander"],
    "Onion": ["Carrot", "Coriander"],
    "Tomato": ["Onion", "Coriander", "Marigold"],
    "Chilli": ["Onion", "Coriander"],
    "Brinjal": ["Cowpea", "Marigold"],
    "Okra": ["Cowpea", "Marigold"],
    "Cabbage": ["Coriander", "Onion"],
    "Cauliflower": ["Coriander", "Onion"],
    "Carrot": ["Onion", "Coriander"],
    "Coriander": ["Onion", "Carrot"],
    "Turmeric": ["Cowpea", "Onion"],
    "Ginger": ["Cowpea"],
    "Garlic": ["Carrot", "Coriander"],
    "Sugarcane": ["Cowpea", "Black Gram", "Field Bean"],
    "Castor": ["Cowpea", "Horse Gram"],
    "Safflower": ["Chickpea", "Lentil"],
    "Papaya": ["Cowpea", "Black Gram"],
    "Banana": ["Cowpea", "Black Gram"],
    "Marigold": ["Tomato", "Brinjal", "Okra"],
}

def apply_crop_expansion(crops, intercrops):
    """Merge the extra catalogue into the dictionaries used by app.py."""
    crops.update(EXTRA_CROPS)
    intercrops.update(EXTRA_INTERCROPS)
    return crops, intercrops
