"""
Investment calculator – cost breakdown + ROI.
Benchmarks are indicative; currency is configurable (default UGX for research).
Works for any region; user can treat units as local currency.
"""

CROP_BENCHMARKS = {
    'Maize': {
        'prep_per_ha': 865000, 'inputs_per_ha': 1112000,
        'labour_per_ha': 741000, 'equipment_per_ha': 371000,
        'yield_t_ha': 4.45, 'price_per_kg': 1200
    },
    'Soybeans': {
        'prep_per_ha': 865000, 'inputs_per_ha': 988000,
        'labour_per_ha': 692000, 'equipment_per_ha': 296000,
        'yield_t_ha': 2.97, 'price_per_kg': 2500
    },
    'Beans': {
        'prep_per_ha': 740000, 'inputs_per_ha': 850000,
        'labour_per_ha': 650000, 'equipment_per_ha': 250000,
        'yield_t_ha': 1.80, 'price_per_kg': 3500
    },
    'Rice': {
        'prep_per_ha': 1112000, 'inputs_per_ha': 1359000,
        'labour_per_ha': 988000, 'equipment_per_ha': 494000,
        'yield_t_ha': 4.94, 'price_per_kg': 2800
    },
    'Robusta Coffee': {
        'prep_per_ha': 1482000, 'inputs_per_ha': 1976000,
        'labour_per_ha': 1235000, 'equipment_per_ha': 865000,
        'yield_t_ha': 3.71, 'price_per_kg': 7500
    },
    'Wheat': {
        'prep_per_ha': 900000, 'inputs_per_ha': 1000000,
        'labour_per_ha': 700000, 'equipment_per_ha': 400000,
        'yield_t_ha': 3.5, 'price_per_kg': 1500
    },
    'Cassava': {
        'prep_per_ha': 600000, 'inputs_per_ha': 500000,
        'labour_per_ha': 800000, 'equipment_per_ha': 200000,
        'yield_t_ha': 12.0, 'price_per_kg': 400
    },
}

YIELD_FACTOR = {'S1': 1.0, 'S2': 0.75, 'S3': 0.50, 'N': 0.20}


def calculate_investment(crop, area_ha, suitability_class, currency='UGX'):
    bm = CROP_BENCHMARKS.get(crop, CROP_BENCHMARKS['Maize'])
    if not area_ha or area_ha <= 0:
        return {}

    factor = YIELD_FACTOR.get(suitability_class, 0.5)

    land_prep = bm['prep_per_ha'] * area_ha
    inputs = bm['inputs_per_ha'] * area_ha
    labour = bm['labour_per_ha'] * area_ha
    equipment = bm['equipment_per_ha'] * area_ha
    total = land_prep + inputs + labour + equipment

    yield_t = bm['yield_t_ha'] * area_ha * factor
    revenue = yield_t * 1000 * bm['price_per_kg']
    profit = revenue - total
    roi = (profit / total * 100) if total > 0 else 0
    payback = (total / profit) if profit > 0 else None

    return {
        'currency': currency,
        'land_prep': round(land_prep),
        'inputs': round(inputs),
        'labour': round(labour),
        'equipment': round(equipment),
        'total_investment': round(total),
        'expected_yield_t': round(yield_t, 2),
        'projected_revenue': round(revenue),
        'net_profit': round(profit),
        'roi_percent': round(roi, 1),
        'payback_years': round(payback, 1) if payback else None,
        'yield_factor': factor,
        'price_per_kg': bm['price_per_kg']
    }


# Rule of thumb shown to the user in small print (same thresholds as the AGRILAND Master Package).
INVEST_MIN_ROI = 25.0
INVEST_MAX_PAYBACK_YEARS = 3.0
CURRENCY = 'UGX'          # benchmark prices and costs are in Uganda shillings; no conversion is done


def recommendation(roi_percent, payback_years, suitability_class=None):
    """Returns (text, level) with level in good | warn | bad."""
    if suitability_class == 'N':
        return 'Do not invest', 'bad'
    if roi_percent is None or roi_percent <= 0:
        return 'Do not invest', 'bad'
    if roi_percent >= INVEST_MIN_ROI and payback_years is not None and 0 < payback_years <= INVEST_MAX_PAYBACK_YEARS:
        return 'Invest', 'good'
    return 'Proceed with caution', 'warn'
