"""Crop recommendations with AI and deterministic built-in fallback."""
from datetime import datetime, timezone

from app.models.insights import AIRecommendation


def built_in_recommendations(assessment, regional=None):
    parts = []
    base = getattr(assessment, 'recommendations', None) if assessment is not None else None
    if base:
        parts.append(str(base))
    if regional:
        verdict = regional.get('verdict')
        if verdict == 'review':
            parts.append('The SoilGrids regional cross-check needs review; confirm the differing soil values with a field or laboratory check.')
        elif verdict == 'consistent':
            parts.append('The regional SoilGrids cross-check is consistent with the available parcel data; confirm conditions in the field.')
        elif regional.get('status') == 'unavailable':
            parts.append('The regional SoilGrids cross-check is unavailable; use a field or laboratory check to confirm manual soil values.')
    parts.append('Confirm crop, fertiliser and irrigation decisions with a local agricultural extension officer and current field conditions.')
    return ' '.join(parts)


def build_recommendation_context(plot, soil, assessment, regional=None, climate=None):
    context = {
        'plot': {
            'area_ha': getattr(plot, 'area_ha', None),
        },
        'next_step': 'passport',
    }
    if soil is not None:
        context['soil'] = {key: getattr(soil, key, None) for key in
                           ('ph', 'nitrogen', 'phosphorus', 'potassium', 'moisture', 'texture', 'drainage',
                            'soil_depth_cm', 'quality_status', 'readings_used', 'readings_validated')}
    if climate is not None:
        context['climate'] = {
            'rainfall_mm': getattr(climate, 'avg_annual_rainfall_mm', None),
            'temp_c': getattr(climate, 'avg_temp_c', None),
        }
    if assessment is not None:
        context['assessment'] = {
            'crop': assessment.crop,
            'suitability_class': assessment.suitability_class,
            'score': assessment.score,
            'recommendations': assessment.recommendations,
            'roi_percent': assessment.roi_percent,
            'payback_years': assessment.payback_years,
        }
        context['finance'] = {
            'currency': assessment.currency or 'UGX',
            'total_investment': assessment.total_investment,
            'projected_revenue': assessment.projected_revenue,
            'net_profit': assessment.net_profit,
            'roi_percent': assessment.roi_percent,
            'payback_years': assessment.payback_years,
        }
    if regional:
        context['regional_check'] = regional
    return context


def ai_prompt(assessment=None, regional=None):
    crop = getattr(assessment, 'crop', None) if assessment is not None else None
    prompt = ('Give practical, cautious crop and soil recommendations using only the FARM DATA and regional cross-check supplied. '
              'Explain the main limiting factors and the next field checks. Treat SoilGrids as regional supporting evidence, '
              'not as a parcel measurement or validation. Use plain text, do not invent measurements, prices or diagnoses, '
              'and do not include names, email addresses or map coordinates.')
    if crop:
        prompt += f' The assessment crop is {crop}.'
    if regional and regional.get('verdict') == 'review':
        prompt += ' The regional cross-check needs review; make that uncertainty clear.'
    return prompt


def recommendation_json(row):
    if row is None:
        return None
    provider = row.provider or ''
    return {
        'id': row.id,
        'plot_id': row.plot_id,
        'assessment_id': row.assessment_id,
        'body': row.body,
        'recommendations': row.body,
        'source': row.source,
        'provider': provider or None,
        'ai_label': ('AI · ' + provider.title()) if row.source == 'ai' and provider else 'Built-in agronomy rules',
        'created_at': row.created_at.isoformat() if row.created_at else None,
    }


def latest_recommendation(assessment_id, user_id):
    return (AIRecommendation.query.filter_by(assessment_id=assessment_id, user_id=user_id)
            .order_by(AIRecommendation.created_at.desc(), AIRecommendation.id.desc()).first())


def ai_daily_count(user_id, start=None):
    start = start or datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    return (AIRecommendation.query.filter_by(user_id=user_id)
            .filter(AIRecommendation.provider.isnot(None), AIRecommendation.created_at >= start).count())
