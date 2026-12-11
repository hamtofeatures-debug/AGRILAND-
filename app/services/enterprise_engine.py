"""
Enterprise feasibility – simple rules using suitability class + enterprise type.
"""

DEFAULTS = {
    'Crop Production': {
        'inputs': 'Seed, fertiliser, crop protection, land preparation',
        'labour': 'Seasonal labour for planting, weeding, harvest',
        'infrastructure': 'Storage, drying space, access road',
    },
    'Livestock Enterprise': {
        'inputs': 'Feed, water, veterinary care, breeding stock',
        'labour': 'Daily herding / feeding and health checks',
        'infrastructure': 'Shelter, water points, fencing',
    },
    'Mixed Farming': {
        'inputs': 'Crop inputs plus feed and basic vet care',
        'labour': 'Shared family or hired labour across seasons',
        'infrastructure': 'Crop storage and simple animal shelter',
    },
}


def suggest_name(enterprise_type, crop=None):
    crop = crop or 'Maize'
    if enterprise_type == 'Livestock Enterprise':
        return 'Small Livestock Enterprise'
    if enterprise_type == 'Mixed Farming':
        return f'Mixed {crop} & Livestock Enterprise'
    return f'Commercial {crop} Enterprise'


def compute_feasibility(suitability_class, enterprise_type, production_system=None):
    """
    Score 0–100. Suitability class is the main driver for crop-based plans.
    """
    base = {'S1': 90, 'S2': 75, 'S3': 55, 'N': 30}.get(suitability_class or 'S2', 60)

    # Livestock / mixed can still be viable when crop class is weak
    if enterprise_type == 'Livestock Enterprise' and suitability_class in ('S3', 'N'):
        base = max(base, 58)
    if enterprise_type == 'Mixed Farming' and suitability_class == 'S3':
        base = max(base, 62)

    system = (production_system or '').lower()
    if 'irrigat' in system:
        base = min(100, base + 5)
    if 'mechan' in system:
        base = min(100, base + 3)
    if 'smallholder' in system or 'subsistence' in system:
        base = max(40, base - 3)

    return round(base, 1)


def build_plan(enterprise_type, enterprise_name, production_system, suitability_class, crop=None):
    enterprise_type = enterprise_type or 'Crop Production'
    defaults = DEFAULTS.get(enterprise_type, DEFAULTS['Crop Production'])
    name = enterprise_name or suggest_name(enterprise_type, crop)
    system = production_system or 'Commercial Rainfed'
    score = compute_feasibility(suitability_class, enterprise_type, system)

    advice = []
    if suitability_class == 'S1':
        advice.append('Land class is strong — enterprise can aim for commercial scale.')
    elif suitability_class == 'S2':
        advice.append('Land is fair — plan good inputs and management.')
    elif suitability_class == 'S3':
        advice.append('Land is weak for pure cropping — improve soil or consider mixed/livestock options.')
    elif suitability_class == 'N':
        advice.append('Land is not suitable for this crop enterprise without major improvement or a different enterprise type.')

    return {
        'enterprise_type': enterprise_type,
        'enterprise_name': name,
        'production_system': system,
        'input_requirements': defaults['inputs'],
        'labour_requirements': defaults['labour'],
        'infrastructure_requirements': defaults['infrastructure'],
        'feasibility_score': score,
        'notes': ' '.join(advice),
        'suitability_class': suitability_class,
        'crop': crop,
    }
