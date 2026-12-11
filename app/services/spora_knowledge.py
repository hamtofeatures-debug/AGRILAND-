"""Fixed farm knowledge used by SPORA. Plain words, general guidance only: no dosages, no chemical names."""

CLASS_MEANING = (
    "AGRILAND rates land for a crop in 4 simple classes:\n\n"
    "• S1: very good land for that crop\n"
    "• S2: fair land. You can still farm well with care\n"
    "• S3: weak land. You need extra work or inputs\n"
    "• N: not good for that crop. Choose another crop or improve the land first\n\n"
    "The class comes from the weakest of 8 land strengths, not from one number."
)

QUALITY_LABELS = {
    'moisture_availability': 'water in the soil',
    'nutrient_availability': 'plant food (N, P, K)',
    'rooting_conditions': 'room for roots (texture)',
    'oxygen_availability': 'drainage',
    'soil_reaction': 'soil acidity (pH)',
    'erosion_hazard': 'risk of soil washing away',
    'rainfall_adequacy': 'rainfall',
    'rooting_depth': 'soil depth',
}

RATING_WORDS = {1: 'very good', 2: 'fair', 3: 'weak', 4: 'poor'}

HOW_IT_WORKS = (
    "Here is how AGRILAND judges land:\n\n"
    "1. Your soil is measured (pH, N, P, K, moisture, texture, drainage, depth).\n"
    "2. Rainfall for your area is added.\n"
    "3. Each of 8 land strengths is rated from very good to poor.\n"
    "4. Each crop has its own demands. The weakest strength that the crop cannot accept decides the class (S1 to N).\n\n"
    "So if one thing is the weak point, fix that first."
)

# Symptoms: general causes to check. Never a diagnosis, never a chemical recommendation.
SYMPTOMS = [
    {'words': ['yellow', 'yellowing', 'pale', 'chlorosis'], 'title': 'Yellow leaves',
     'causes': ["Not enough nitrogen. Older, lower leaves go yellow first.",
                "Water standing around the roots (poor drainage after heavy rain).",
                "Drought stress.",
                "Soil that is too acid or too alkaline, so plants cannot take up food.",
                "A virus or pest. Yellow streaks along the leaf often point to a disease."],
     'checks': ["Are the old leaves or the young leaves yellow?", "Is it the whole field or only low, wet spots?",
                "Did the yellowing start after heavy rain or after a dry spell?"],
     'soil': 'nutrient_availability'},
    {'words': ['purple', 'purplish', 'reddish'], 'title': 'Purple leaves',
     'causes': ["Not enough phosphorus, especially in young plants.", "Cold nights.", "Very acid soil."],
     'checks': ["Is it only young plants?", "Does it clear when the weather warms up?"], 'soil': 'nutrient_availability'},
    {'words': ['scorch', 'scorched', 'burnt', 'burn', 'brown', 'edges'], 'title': 'Brown or burnt leaf edges',
     'causes': ["Not enough potassium.", "Drought or hot wind.", "Too much salt in the soil."],
     'checks': ["Are the edges of the OLD leaves brown?", "Is the soil very dry?"], 'soil': 'nutrient_availability'},
    {'words': ['wilt', 'wilting', 'droop', 'drooping'], 'title': 'Wilting plants',
     'causes': ["Not enough water.", "Too much water: roots rot and cannot drink.",
                "A wilt disease or pests eating the roots or stem."],
     'checks': ["Is the soil dry or soggy at root depth?", "Does the plant recover in the evening?",
                "Is the stem base rotten, or are there tunnels in the stem?"], 'soil': 'moisture_availability'},
    {'words': ['stunt', 'stunted', 'small', 'slow'], 'title': 'Slow, stunted growth',
     'causes': ["Low plant food.", "Hard or shallow soil that roots cannot enter.", "Weeds taking the water and food.",
                "Too little or too much water."],
     'checks': ["Is it the whole field or patches?", "Are the roots short and twisted?"], 'soil': 'nutrient_availability'},
    {'words': ['hole', 'holes', 'ragged', 'chewed', 'caterpillar', 'armyworm', 'worm'], 'title': 'Holes or ragged leaves',
     'causes': ["Caterpillars. In maize, fall armyworm hides in the young leaf funnel and leaves wet sawdust-like droppings.",
                "Beetles or grasshoppers.", "Hail damage."],
     'checks': ["Look inside the young leaf funnel early in the morning.", "Are there droppings or the insects themselves?"],
     'soil': None, 'extension': True},
    {'words': ['spot', 'spots', 'blight', 'rust', 'mildew', 'mold', 'mould', 'fungus', 'fungal', 'disease'],
     'title': 'Spots, rust or mould on leaves',
     'causes': ["Fungal disease, common in warm, humid weather.", "Plants too close together, so leaves stay wet."],
     'checks': ["What colour and shape are the spots?", "Did it start after a wet spell?"], 'soil': None, 'extension': True},
    {'words': ['rot', 'rotting', 'rotten'], 'title': 'Rotting roots or stems',
     'causes': ["Water standing in the field.", "Fungus in wet soil.", "Pests that damage the root or stem first."],
     'checks': ["Does water stay on the field after rain?", "Is the plant soft and smelly at the base?"],
     'soil': 'oxygen_availability', 'extension': True},
    {'words': ['pest', 'insect', 'bug', 'aphid', 'locust', 'borer'], 'title': 'Insects on the crop',
     'causes': ["Many insects are harmless or even helpful. Some, like stem borers and aphids, hurt the crop."],
     'checks': ["What do the insects look like, and what damage do you see?", "Are they on leaves, stems or roots?"],
     'soil': None, 'extension': True},
]

EXTENSION_LINE = ("For pests and diseases, show a fresh sample or a clear photo to your local extension officer. "
                  "They can name the problem and tell you what is safe to use and how much. "
                  "Do not spray anything unknown on your crop.")

AMOUNTS_REPLY = (
    "I cannot give an amount for lime, fertiliser, seed or spray, because the right amount depends on your crop, "
    "your soil test and the product you use. A wrong amount costs money or burns the crop.\n\n"
    "What to do:\n"
    "• Use a lab or an extension officer to work out the amount from your soil numbers.\n"
    "• Follow the instructions on the product bag or label.\n"
    "• Try it on a small strip first and compare with a strip without it.\n"
    "• Compost and manure are safe to add in good quantity."
)

CONCEPTS = {
    'ph': ("pH tells you if soil is acid or not. Most crops like pH between 5.5 and 7.0.\n"
           "• Too low (acid): plants struggle to take up food\n• Too high: some foods get locked in the soil"),
    'nutrients': ("Plants need food from the soil.\n• N (nitrogen): green leaves and growth\n"
                  "• P (phosphorus): roots and flowers\n• K (potassium): strength and yield"),
    'moisture': ("Water in the soil is very important.\n• Too dry: plants wilt and yield falls\n"
                 "• Too wet with poor drainage: roots can rot\n\n"
                 "Help: mulch with dry grass, add compost to hold water, harvest rain, and match the crop to your rain."),
    'texture': ("Soil texture is how the soil feels: sand, loam or clay.\n• Sandy: drains fast, needs more water and organic matter\n"
                "• Loam: usually best for many crops\n• Clay: holds water and can be hard when dry\n\n"
                "If water sits on top after rain, drainage is poor. Raise the beds or choose a crop that likes wetter soil."),
    'depth': ("Deep soil gives roots room to find water and food. Shallow soil dries out fast and limits big crops like coffee.\n"
              "Organic matter (compost, manure, mulch) improves almost every soil."),
    'verified': ("A reading is marked VERIFIED only when all of these are true:\n"
                 "• the values are in a believable range\n• the SoilScan itself sent the reading over Wi-Fi\n"
                 "• the SoilScan had a valid calibration certificate\n• your phone's GPS was within 50 m of the planned sampling point\n\n"
                 "Readings you type in, or that your phone relays, are still used, but marked NOT VERIFIED."),
}
