import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from uuid import UUID

from dotenv import load_dotenv
from fastapi import Header, HTTPException

load_dotenv()


@dataclass(frozen=True)
class AuthenticatedAdmin:
    admin_id: UUID
    tenant_id: UUID
    email: str
    name: str
    role: str


@dataclass(frozen=True)
class ProcessTicketAuth:
    is_service: bool
    admin: AuthenticatedAdmin | None = None


def _get_auth_secret() -> bytes:
    secret = os.getenv("DASHBOARD_AUTH_SECRET")
    if not secret:
        raise RuntimeError("DASHBOARD_AUTH_SECRET must be configured.")
    return secret.encode("utf-8")


def hash_password(password: str) -> str:
    """Hash a password with scrypt + random 16-byte salt."""
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
    return f"scrypt${salt}${base64.b64encode(dk).decode('ascii')}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored scrypt hash."""
    try:
        scheme, salt, b64_dk = stored_hash.split("$", 2)
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    expected = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
    actual = base64.b64decode(b64_dk.encode("ascii"))
    return hmac.compare_digest(expected, actual)


def create_access_token(admin: dict, expires_in: int = 86400 * 7) -> str:
    """Issue a signed HMAC-SHA256 bearer token scoped to admin's tenant_id."""
    payload = {
        "sub": str(admin["id"]),
        "tenant_id": str(admin["tenant_id"]),
        "email": admin["email"],
        "name": admin["name"],
        "role": admin.get("role", "admin"),
        "exp": int(time.time()) + expires_in,
    }
    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(_get_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_access_token(token: str) -> AuthenticatedAdmin:
    """Verify bearer token signature and expiry; return AuthenticatedAdmin."""
    try:
        payload_b64, sig = token.split(".", 1)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Malformed authorization token.") from exc

    expected = hmac.new(_get_auth_secret(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise HTTPException(status_code=401, detail="Invalid authorization token.")

    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    if int(payload.get("exp", 0)) < int(time.time()):
        raise HTTPException(status_code=401, detail="Authorization token expired.")

    return AuthenticatedAdmin(
        admin_id=UUID(payload["sub"]),
        tenant_id=UUID(payload["tenant_id"]),
        email=payload["email"],
        name=payload["name"],
        role=payload.get("role", "admin"),
    )


async def _get_current_user(
    authorization: str | None = Header(default=None),
    x_neon_user_email: str | None = Header(default=None),
    x_neon_user_name: str | None = Header(default=None),
    x_neon_ts: str | None = Header(default=None),
    x_neon_nonce: str | None = Header(default=None),
    x_neon_sig: str | None = Header(default=None),
) -> AuthenticatedAdmin:
    """
    FastAPI dependency extracting tenant_id strictly from either:
    1) Verified Bearer token (scrypt login / API tests), OR
    2) Verified Neon Auth Next.js server proxy headers (signed HMAC + 60s window + nonce replay check).
    """
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        admin = verify_access_token(token)
        from services.tenant_status import require_active_tenant
        from tools import db_pool
        await require_active_tenant(admin.tenant_id)
        current = await db_pool.fetch_one("""SELECT id, tenant_id, email, name, role FROM tenant_admins
                                            WHERE tenant_id = %s AND id = %s""", (admin.tenant_id, admin.admin_id))
        if not current:
            raise HTTPException(status_code=401, detail="Account is unavailable.")
        return AuthenticatedAdmin(admin_id=current["id"], tenant_id=current["tenant_id"], email=current["email"],
                                  name=current["name"], role=current["role"])

    if x_neon_user_email and x_neon_ts and x_neon_sig:
        if not x_neon_nonce or not x_neon_nonce.strip():
            raise HTTPException(status_code=401, detail="Missing Neon proxy nonce.")
        try:
            ts = int(x_neon_ts)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail="Invalid Neon proxy timestamp.") from exc
        if abs(time.time() - ts) > 60:
            raise HTTPException(status_code=401, detail="Expired Neon proxy signature.")

        nonce = x_neon_nonce.strip()
        basestring = f"{x_neon_user_email.strip().lower()}:{ts}:{nonce}".encode("utf-8")
        expected = hmac.new(_get_auth_secret(), basestring, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, x_neon_sig):
            raise HTTPException(status_code=401, detail="Invalid Neon proxy signature.")

        from tools import db_pool

        await db_pool.execute("DELETE FROM proxy_nonces WHERE created_at < now() - interval '5 minutes'")
        claimed = await db_pool.fetch_one(
            "INSERT INTO proxy_nonces (nonce) VALUES (%s) ON CONFLICT (nonce) DO NOTHING RETURNING nonce",
            (nonce,),
        )
        if not claimed:
            raise HTTPException(status_code=401, detail="Replayed Neon proxy nonce.")

        from tools.database.admins import create_tenant_admin, get_admin_by_email

        email = x_neon_user_email.strip().lower()
        admin = await get_admin_by_email(email)
        if not admin:
            default_tenant = os.getenv("TENANT_ID")
            if not default_tenant:
                raise HTTPException(status_code=403, detail="No tenant provisioned for this account.")
            from services.tenant_status import require_active_tenant
            await require_active_tenant(UUID(default_tenant))
            admin_id = await create_tenant_admin(
                tenant_id=UUID(default_tenant),
                email=email,
                password=secrets.token_urlsafe(24),
                name=x_neon_user_name or email.split("@")[0],
            )
            return AuthenticatedAdmin(
                admin_id=admin_id,
                tenant_id=UUID(default_tenant),
                email=email,
                name=x_neon_user_name or email.split("@")[0],
                role="admin",
            )

        from services.tenant_status import require_active_tenant
        await require_active_tenant(admin["tenant_id"])
        return AuthenticatedAdmin(
            admin_id=admin["id"],
            tenant_id=admin["tenant_id"],
            email=admin["email"],
            name=admin["name"],
            role=admin.get("role", "admin"),
        )

    raise HTTPException(status_code=401, detail="Missing authorization credentials.")


async def get_current_admin(
    authorization: str | None = Header(default=None), x_neon_user_email: str | None = Header(default=None),
    x_neon_user_name: str | None = Header(default=None), x_neon_ts: str | None = Header(default=None),
    x_neon_nonce: str | None = Header(default=None), x_neon_sig: str | None = Header(default=None),
) -> AuthenticatedAdmin:
    user = await _get_current_user(authorization, x_neon_user_email, x_neon_user_name, x_neon_ts, x_neon_nonce, x_neon_sig)
    if user.role not in {"admin", "owner"}:
        raise HTTPException(status_code=403, detail="Administrator access is required.")
    return user


async def get_current_action_reviewer(
    authorization: str | None = Header(default=None), x_neon_user_email: str | None = Header(default=None),
    x_neon_user_name: str | None = Header(default=None), x_neon_ts: str | None = Header(default=None),
    x_neon_nonce: str | None = Header(default=None), x_neon_sig: str | None = Header(default=None),
) -> AuthenticatedAdmin:
    user = await _get_current_user(authorization, x_neon_user_email, x_neon_user_name, x_neon_ts, x_neon_nonce, x_neon_sig)
    if user.role not in {"reviewer", "admin", "owner"}:
        raise HTTPException(status_code=403, detail="Reviewer access is required.")
    return user


async def require_superadmin(
    x_superadmin_key: str | None = Header(default=None),
) -> bool:
    """Verify X-Superadmin-Key header against SUPERADMIN_API_KEY in constant time."""
    expected = os.getenv("SUPERADMIN_API_KEY", "")
    if not expected:
        raise HTTPException(status_code=503, detail="SUPERADMIN_API_KEY is not configured.")
    if not x_superadmin_key or not hmac.compare_digest(x_superadmin_key, expected):
        raise HTTPException(status_code=403, detail="Invalid superadmin key.")
    return True


async def get_process_ticket_auth(
    x_service_key: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
    x_neon_user_email: str | None = Header(default=None),
    x_neon_user_name: str | None = Header(default=None),
    x_neon_ts: str | None = Header(default=None),
    x_neon_nonce: str | None = Header(default=None),
    x_neon_sig: str | None = Header(default=None),
) -> ProcessTicketAuth:
    """Allow either X-Service-Key (for scripts/tests) or an authenticated admin."""
    if x_service_key is not None:
        expected = os.getenv("SERVICE_API_KEY", "")
        if not expected:
            raise HTTPException(status_code=503, detail="SERVICE_API_KEY is not configured.")
        if not hmac.compare_digest(x_service_key, expected):
            raise HTTPException(status_code=403, detail="Invalid service key.")
        return ProcessTicketAuth(is_service=True, admin=None)

    admin = await get_current_admin(
        authorization=authorization,
        x_neon_user_email=x_neon_user_email,
        x_neon_user_name=x_neon_user_name,
        x_neon_ts=x_neon_ts,
        x_neon_nonce=x_neon_nonce,
        x_neon_sig=x_neon_sig,
    )
    return ProcessTicketAuth(is_service=False, admin=admin)
