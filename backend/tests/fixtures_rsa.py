"""Fixtures RSA pour les tests de crypto JWT réelle (JWKS ↔ signature)."""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


def _b64url_uint(n: int) -> str:
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def make_rsa_jwks(kid: str) -> tuple[dict, str]:
    """Génère une paire RSA 2048 → (jwks_dict standard, pem_clé_privée).

    Le jwks est consommable par PyJWKClient (kty/kid/use/alg/n/e) ;
    le PEM sert à signer les tokens de test (PyJWT, RS256).
    """
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub = key.public_key().public_numbers()
    jwks = {
        "keys": [
            {
                "kty": "RSA",
                "kid": kid,
                "use": "sig",
                "alg": "RS256",
                "n": _b64url_uint(pub.n),
                "e": _b64url_uint(pub.e),
            }
        ]
    }
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    return jwks, pem
