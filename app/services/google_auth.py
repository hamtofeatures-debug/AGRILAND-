"""Verification of Google Sign-In ID tokens (signature, expiry, audience and issuer)."""


def verify_google_credential(token, client_id):
    """Return the verified claims of a Google ID token, or raise ValueError.

    google-auth downloads Google's public signing keys (cached) and checks the RS256 signature,
    `exp`, `aud == client_id` and `iss` in {accounts.google.com, https://accounts.google.com}.
    """
    from google.auth.transport import requests as g_requests
    from google.oauth2 import id_token

    try:
        return id_token.verify_oauth2_token(token, g_requests.Request(), client_id,
                                            clock_skew_in_seconds=10)
    except Exception as exc:                      # google-auth raises ValueError / TransportError
        raise ValueError(str(exc)) from exc
