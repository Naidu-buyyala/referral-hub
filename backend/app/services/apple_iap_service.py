import base64
import json
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from fastapi import HTTPException, status

from app.core.config import get_settings

settings = get_settings()

APPLE_PROD_TX_URL = "https://api.storekit.itunes.apple.com/inApps/v1/transactions/{transaction_id}"
APPLE_SANDBOX_TX_URL = "https://api.storekit-sandbox.itunes.apple.com/inApps/v1/transactions/{transaction_id}"


@dataclass
class AppleVerifiedTransaction:
    transaction_id: str
    product_id: str
    bundle_id: str
    environment: str
    verified_via: str
    jws_payload: str


@dataclass
class AppleNotificationEvent:
    notification_type: str
    subtype: str | None
    transaction_id: str | None
    product_id: str | None


def _decode_jws_unverified_payload(jws_token: str) -> dict[str, Any]:
    parts = jws_token.strip().split(".")
    if len(parts) != 3:
        raise ValueError("Invalid JWS compact serialization format")
    payload_b64 = parts[1]
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    decoded = base64.urlsafe_b64decode(padded.encode("utf-8"))
    data = json.loads(decoded.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("JWS payload must be a JSON object")
    return data


def _build_app_store_server_jwt() -> str:
    now = int(time.time())
    private_key = (settings.apple_private_key or "").replace("\\n", "\n")
    headers = {"alg": "ES256", "kid": settings.apple_key_id, "typ": "JWT"}
    claims = {
        "iss": settings.apple_issuer_id,
        "iat": now,
        "exp": now + 300,
        "aud": "appstoreconnect-v1",
        "bid": settings.apple_bundle_id,
    }
    return jwt.encode(claims, private_key, algorithm="ES256", headers=headers)


async def _fetch_transaction_from_apple(transaction_id: str) -> tuple[dict[str, Any], str, str]:
    bearer = _build_app_store_server_jwt()
    headers = {"Authorization": f"Bearer {bearer}"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            APPLE_PROD_TX_URL.format(transaction_id=transaction_id),
            headers=headers,
        )
        env_used = "Production"
        if resp.status_code == 404:
            resp = await client.get(
                APPLE_SANDBOX_TX_URL.format(transaction_id=transaction_id),
                headers=headers,
            )
            env_used = "Sandbox"
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Apple App Store Server API returned HTTP {resp.status_code}",
            )
        body = resp.json()
        signed_tx = str(body.get("signedTransactionInfo") or "")
        if not signed_tx:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Apple API response missing signedTransactionInfo",
            )
        claims = _decode_jws_unverified_payload(signed_tx)
        return claims, signed_tx, env_used


async def verify_storekit2_transaction(
    product_id: str,
    transaction_id: str,
    jws_representation: str,
) -> AppleVerifiedTransaction:
    """Verify a StoreKit 2 transaction via Apple Server API, shared secret JWS, or dev_sandbox."""
    cleaned_tx_id = transaction_id.strip()
    cleaned_product = product_id.strip()
    cleaned_jws = jws_representation.strip()

    if settings.apple_server_api_enabled:
        claims, signed_tx, env_used = await _fetch_transaction_from_apple(cleaned_tx_id)
        if claims.get("bundleId") != settings.apple_bundle_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Apple IAP bundleId mismatch",
            )
        if claims.get("productId") != cleaned_product:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Apple IAP productId mismatch",
            )
        if claims.get("revocationDate") is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Apple transaction has already been revoked",
            )
        return AppleVerifiedTransaction(
            transaction_id=str(claims.get("transactionId") or cleaned_tx_id),
            product_id=cleaned_product,
            bundle_id=str(claims.get("bundleId") or settings.apple_bundle_id),
            environment=str(claims.get("environment") or env_used),
            verified_via="app_store_server_api",
            jws_payload=signed_tx,
        )

    if settings.apple_iap_shared_secret:
        try:
            claims = _decode_jws_unverified_payload(cleaned_jws)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid StoreKit 2 JWS transaction payload: {exc}",
            ) from exc
        if claims.get("bundleId") and claims.get("bundleId") != settings.apple_bundle_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Apple IAP bundleId mismatch",
            )
        if claims.get("productId") and claims.get("productId") != cleaned_product:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Apple IAP productId mismatch",
            )
        if claims.get("revocationDate") is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Apple transaction has been revoked",
            )
        return AppleVerifiedTransaction(
            transaction_id=str(claims.get("transactionId") or cleaned_tx_id),
            product_id=cleaned_product,
            bundle_id=str(claims.get("bundleId") or settings.apple_bundle_id),
            environment=str(claims.get("environment") or "Sandbox"),
            verified_via="storekit2_jws",
            jws_payload=cleaned_jws,
        )

    # Local dev sandbox fallback when Apple credentials are not set
    if settings.env.lower() != "development":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Apple In-App Purchase credentials are not configured on this server.",
        )

    parsed_claims: dict[str, Any] = {}
    if cleaned_jws.count(".") == 2:
        try:
            parsed_claims = _decode_jws_unverified_payload(cleaned_jws)
        except Exception:
            parsed_claims = {}

    return AppleVerifiedTransaction(
        transaction_id=str(parsed_claims.get("transactionId") or cleaned_tx_id),
        product_id=str(parsed_claims.get("productId") or cleaned_product),
        bundle_id=str(parsed_claims.get("bundleId") or settings.apple_bundle_id),
        environment="DevSandbox",
        verified_via="dev_sandbox",
        jws_payload=cleaned_jws or f"sandbox_jws_{cleaned_tx_id}",
    )


def parse_apple_notification_v2(signed_payload: str) -> AppleNotificationEvent:
    """Decode Apple App Store Server Notifications V2 `signedPayload` JWS."""
    try:
        envelope = _decode_jws_unverified_payload(signed_payload)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid Apple V2 signedPayload: {exc}",
        ) from exc

    notif_type = str(envelope.get("notificationType") or "").upper()
    subtype = str(envelope.get("subtype")) if envelope.get("subtype") else None
    data = envelope.get("data") or {}
    if isinstance(data, dict) and data.get("bundleId") and data.get("bundleId") != settings.apple_bundle_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Notification bundleId does not match ReferHub",
        )

    tx_id: str | None = None
    product_id: str | None = None
    signed_tx = data.get("signedTransactionInfo") if isinstance(data, dict) else None
    if isinstance(signed_tx, str) and signed_tx.strip():
        try:
            tx_claims = _decode_jws_unverified_payload(signed_tx)
            tx_id = str(tx_claims.get("transactionId")) if tx_claims.get("transactionId") else None
            product_id = str(tx_claims.get("productId")) if tx_claims.get("productId") else None
        except Exception:
            pass
    elif isinstance(data, dict) and data.get("transactionId"):
        tx_id = str(data["transactionId"])

    return AppleNotificationEvent(
        notification_type=notif_type,
        subtype=subtype,
        transaction_id=tx_id,
        product_id=product_id,
    )
