"""Human-readable parcel identifiers (like the Master Package: P-GULU-3F9A / AGR-GUL-1B2C3D)."""
import re
import secrets


def _letters(text, n, fallback):
    letters = re.sub(r'[^A-Za-z]', '', text or '').upper()
    return (letters[:n] or fallback)[:n].ljust(n, 'X')


def new_codes(district):
    """Return (parcel_code, assessment_ref) for a parcel in `district`."""
    return (f'P-{_letters(district, 4, "AGRI")}-{secrets.token_hex(2).upper()}',
            f'AGR-{_letters(district, 3, "AGR")}-{secrets.token_hex(3).upper()}')
