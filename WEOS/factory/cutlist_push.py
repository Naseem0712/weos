"""Send private-by-default CutList Web Push alerts to opted-in vendor devices."""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
import logging
import re
from urllib.parse import urlsplit

from WEOS.db.durable_store import mutate_json
from WEOS.db.engine import init_db, session_scope

_LOG = logging.getLogger(__name__)
_KEY = "weos:push:vapid:v1"
_SUB_KIND = "cutlist_push_subscription"
_SUB = "weos:push:sub:"
_CONTACT = "https://weos.allukraft.com"
_MAX_DEVICES = 24


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(value: str, *, size: int) -> bytes:
    if not isinstance(value, str) or len(value) > 100 or not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value):
        raise ValueError("Browser notification subscription is invalid.")
    try:
        data = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except ValueError as exc:
        raise ValueError("Browser notification subscription is invalid.") from exc
    if len(data) != size:
        raise ValueError("Browser notification subscription is invalid.")
    return data


def _db():
    if not init_db().get("ok"):
        raise RuntimeError("Notification storage unavailable")


@lru_cache(maxsize=1)
def _vapid_pair() -> dict[str, str]:
    """Generate one app keypair; all Railway workers and redeploys reuse it."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    _db()

    def reuse_or_make(existing, _session):
        if isinstance(existing, dict) and existing.get("private") and existing.get("public"):
            return existing
        private = ec.generate_private_key(ec.SECP256R1())
        return {
            "private": _b64(private.private_bytes(serialization.Encoding.DER,
                                                   serialization.PrivateFormat.PKCS8,
                                                   serialization.NoEncryption())),
            "public": _b64(private.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)),
        }

    return mutate_json(_KEY, "cutlist_push_private_key", reuse_or_make, create=True)


def vapid_public_key() -> str:
    return _vapid_pair()["public"]


def _provider_endpoint(value: str) -> str:
    """Only vendor browser push providers; redirects never followed."""
    if not isinstance(value, str) or len(value) > 2000 or re.search(r"[\x00-\x20\x7f\\]", value):
        raise ValueError("Browser notification endpoint is invalid.")
    url = urlsplit(value)
    host = url.hostname or ""
    supported = (
        host in {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
        or host.endswith(".web.push.apple.com")
        or host.endswith(".notify.windows.com")
    )
    if (url.scheme != "https" or not supported or url.username is not None or url.password is not None
            or url.port not in {None, 443} or not url.path or url.path == "/" or url.fragment):
        raise ValueError("This browser notification provider is not supported.")
    return value


def _sub_key(endpoint: str) -> str:
    return _SUB + sha256(endpoint.encode()).hexdigest()


class DeviceAlreadyRegistered(ValueError):
    pass


def register_subscription(gst: str, token: str, endpoint: str, p256dh: str, auth: str) -> None:
    from cryptography.hazmat.primitives.asymmetric import ec
    from WEOS.factory.company_store import hash_session_token

    endpoint = _provider_endpoint(endpoint)
    # Validate and normalize to the representation accepted by pywebpush.
    pkey = _unb64(p256dh, size=65)
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pkey)
    key = _sub_key(endpoint)
    payload = {
        "gst": gst,
        "sessionHash": hash_session_token(token, gst),
        "endpoint": endpoint,
        "keys": {"p256dh": _b64(pkey), "auth": _b64(_unb64(auth, size=16))},
        "updatedAt": datetime.now(timezone.utc).isoformat(),
    }

    def update(current, _session):
        if isinstance(current, dict) and current.get("gst") != gst:
            raise DeviceAlreadyRegistered("This browser already has alerts for another workspace. Disable its old browser subscription, then enable alerts here.")
        return payload

    mutate_json(key, _SUB_KIND, update, create=True)


def remove_subscription(gst: str, endpoint: str, *, session_hash: str | None = None) -> None:
    from sqlalchemy import delete
    from WEOS.db.models import DurableRecord

    _db()
    with session_scope() as session:
        conditions = [DurableRecord.key == _sub_key(_provider_endpoint(endpoint)),
                      DurableRecord.kind == _SUB_KIND, DurableRecord.payload["gst"].as_string() == gst]
        if session_hash:
            conditions.append(DurableRecord.payload["sessionHash"].as_string() == session_hash)
        session.execute(delete(DurableRecord).where(*conditions))


def _subscribed_devices(gst: str) -> list[dict]:
    from sqlalchemy import select
    from WEOS.db.models import DurableRecord
    from WEOS.factory.company_store import company_gst_key

    _db()
    with session_scope() as session:
        sessions = session.scalar(select(DurableRecord.payload["loginSessions"])
                                  .where(DurableRecord.key == company_gst_key(gst), DurableRecord.kind == "company"))
        now = datetime.now(timezone.utc).isoformat()
        active = {item.get("hash") for item in sessions or [] if isinstance(item, dict)
                  and item.get("hash") and str(item.get("expiresAt") or "") > now}
        if not active:
            return []
        return list(session.scalars(select(DurableRecord.payload)
                                    .where(DurableRecord.kind == _SUB_KIND,
                                           DurableRecord.payload["gst"].as_string() == gst,
                                           DurableRecord.payload["sessionHash"].as_string().in_(active))
                                    .order_by(DurableRecord.updated_at.desc()).limit(_MAX_DEVICES)).all())


def _send_one(device: dict, message: str, private: str) -> bool:
    from pywebpush import WebPushException, webpush
    import requests

    class NoRedirects(requests.Session):
        def post(self, url, *args, **kwargs):
            _provider_endpoint(url)
            kwargs["allow_redirects"] = False
            return super().post(url, *args, **kwargs)

    try:
        with NoRedirects() as request:
            webpush(
                subscription_info={"endpoint": _provider_endpoint(device["endpoint"]), "keys": device["keys"]},
                data=message, vapid_private_key=private, vapid_claims={"sub": _CONTACT},
                ttl=3600, timeout=4, requests_session=request,
            )
        return True
    except WebPushException as exc:
        if exc.response is not None and exc.response.status_code in (404, 410):
            try:
                remove_subscription(device["gst"], device["endpoint"], session_hash=device["sessionHash"])
            except Exception:
                _LOG.warning("Expired device notification could not be retired")
        else:
            _LOG.warning("Vendor push provider did not accept alert (HTTP %s)",
                         exc.response.status_code if exc.response is not None else "unknown")
    except Exception:
        _LOG.warning("Vendor device notification delivery failed")
    return False


def test_device_alert(gst: str, token: str, endpoint: str) -> bool:
    from WEOS.db.durable_store import get_json
    from WEOS.factory.company_store import hash_session_token
    from WEOS.factory.proposal_notifications import unread_count

    device = get_json(_sub_key(_provider_endpoint(endpoint)))
    if (not isinstance(device, dict) or device.get("gst") != gst
            or device.get("sessionHash") != hash_session_token(token, gst)):
        raise ValueError("This device is not registered for your current sign-in. Re-enable alerts here.")
    message = json.dumps({"type":"new-customer-proposal", "event":"test", "count":unread_count(gst)})
    return _send_one(device, message, _vapid_pair()["private"])


def enqueue_proposal_push(company_gst: str, notification_id: str) -> None:
    """Called by FastAPI after the verified proposal transaction and response."""
    from WEOS.factory.proposal_notifications import get_notice, unread_count

    try:
        notice = get_notice(company_gst, notification_id)
        if not notice or notice.get("read"):
            return
        devices = _subscribed_devices(company_gst)
        if not devices:
            return
        private = _vapid_pair()["private"]
        # Only the authenticated app displays names, quotes, notes and amounts.
        message = json.dumps({"type": "new-customer-proposal", "count": unread_count(company_gst),
                              "noticeId": notice["id"],
                              **({"event": notice["event"]} if notice.get("event") in {"approved","amount-question","missing-payment"} else {})}, separators=(",", ":"))
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda device: _send_one(device, message, private), devices))
    except Exception:
        _LOG.warning("Could not prepare a CutList proposal push")
