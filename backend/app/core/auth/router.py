"""Authentication router with rate limiting."""

import secrets
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from jose import JWTError
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.core.events import EventType, event_bus
from app.core.plugins import module_registry
from app.core.schemas import ApiResponse, PaginatedApiResponse
from app.database import get_db

from .cookies import (
    ACCESS_COOKIE,
    CSRF_COOKIE,
    REFRESH_COOKIE,
    clear_session_cookies,
    new_csrf_token,
    set_session_cookies,
)
from .country_presets import COUNTRY_PRESETS, GENERIC, get_preset, tax_id_matches
from .dependencies import (
    ClinicContext,
    block_in_demo,
    get_clinic_context,
    get_current_user,
    require_permission,
)
from .mfa import MfaChallengeResponse, mfa_status, new_challenge, no_store
from .models import Clinic, ClinicMembership, Role, User, UserMfaTotp
from .permissions import (
    CORE_PERMISSIONS,
    PROFESSIONAL_ROLES,
    ROLES,
    expand_permissions,
)
from .rbac import granted_permissions_for, has_permission_for, resolve_role_id
from .schemas import (
    AuthResponse,
    ClinicMetadataResponse,
    ClinicMetadataUpdate,
    ClinicResponse,
    InviteLinkResponse,
    MeResponse,
    ProfessionalResponse,
    SetPasswordRequest,
    SetupPresetsResponse,
    SetupStatusResponse,
    SystemSetup,
    TokenRefresh,
    TokenResponse,
    UserCreate,
    UserResponse,
    UserUpdate,
    UserWithRoleResponse,
)
from .service import (
    RefreshTokenError,
    create_access_token,
    create_invite_token,
    decode_token,
    hash_password,
    revoke_all_for_user,
    revoke_family,
    rotate_refresh_token,
    unused_password_hash,
    validate_password_strength,
    verify_password,
)
from .sessions import client_ip, start_session

router = APIRouter(prefix="/auth", tags=["auth"])
# Rate limiting is on everywhere except test runs (#530): a reachable
# non-production deploy (staging, preview, default compose on a public
# host, or a typo in ENVIRONMENT) otherwise has unbounded password
# brute force. pytest sets TESTING=true via conftest; CI e2e sets it in
# its .env (its specs log in far above 5/minute).
_limiter_enabled = not settings.TESTING
limiter = Limiter(key_func=get_remote_address, enabled=_limiter_enabled)


async def _role_is_valid_for_clinic(db: AsyncSession, clinic_id: UUID, role: str) -> bool:
    """A role name is valid if it's a system role or a custom role owned by
    ``clinic_id`` (issue #46 allows admins to assign clinic-created roles)."""
    if role in ROLES:
        return True
    if not settings.RBAC_FROM_DB:
        # The static grant map knows nothing about custom roles; assigning one
        # would lock the member out of everything.
        return False
    return (
        await db.execute(select(Role.id).where(Role.clinic_id == clinic_id, Role.name == role))
    ).scalars().first() is not None


async def _resolve_refresh_rate_key(request: Request) -> None:
    """Key the refresh limiter by user, not IP.

    A shared edge proxy (Cloudflare → Nuxt SSR → backend) collapses every
    real client to the same socket peer, so an IP-keyed limiter caps the
    whole tenant after a handful of refreshes. Decoding the refresh token
    here gives a per-user bucket; we fall back to the proxy-aware client
    IP if the body is missing or unreadable.

    SlowAPI calls ``key_func`` synchronously, so an async key function
    hands it an un-awaited coroutine and every request gets its own
    bucket (#1495). This runs as a route dependency instead, which FastAPI
    awaits before the limiter's wrapper runs, and stores the key on
    ``request.state`` for ``_refresh_rate_key`` to read.
    """
    key = get_remote_address(request)
    # The browser's cookie-only refresh sends no body: read the cookie
    # first, or ``request.json()`` raises and the cookie branch is skipped
    # (IP-keyed bucket shared by the whole tenant behind the proxy).
    token: str | None = request.cookies.get(REFRESH_COOKIE)
    try:
        if not token:
            body = await request.json()
            token = body.get("refresh_token") if isinstance(body, dict) else None
        if token:
            payload = decode_token(token)
            sub = payload.get("sub")
            if sub:
                key = f"refresh:{sub}"
    except Exception:
        pass
    request.state.refresh_rate_key = key


def _refresh_rate_key(request: Request) -> str:
    """Sync ``key_func`` for SlowAPI: the key ``_resolve_refresh_rate_key``
    stored, or the client IP if the dependency did not run."""
    return getattr(request.state, "refresh_rate_key", None) or get_remote_address(request)


@router.get("/setup/status", response_model=ApiResponse[SetupStatusResponse])
async def setup_status(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[SetupStatusResponse]:
    """Whether the system already has an account (drives the first-run wizard)."""
    count = await db.scalar(select(func.count()).select_from(User))
    return ApiResponse(data=SetupStatusResponse(initialized=bool(count)))


@router.get("/setup/presets", response_model=ApiResponse[SetupPresetsResponse])
async def setup_presets() -> ApiResponse[SetupPresetsResponse]:
    """Country presets for the first-run wizard (public — the wizard runs pre-auth)."""
    return ApiResponse(
        data=SetupPresetsResponse(
            countries=[p.to_dict() for p in COUNTRY_PRESETS.values()],
            fallback=GENERIC.to_dict(),
        )
    )


@router.post("/setup", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/hour")
async def setup(
    request: Request,
    response: Response,
    data: SystemSetup,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse:
    """First-run: create the first admin account and its clinic, then log them in.

    Self-closing: once any user exists the system is initialized and this
    endpoint returns 409.
    """
    # ponytail: guard por count==0; una carrera entre dos setups simultáneos es
    # despreciable en un arranque de operador único. Subir a constraint/lock solo
    # si esto se vuelve multi-tenant self-serve.
    existing = await db.scalar(select(func.count()).select_from(User))
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="System already initialized",
        )

    is_valid, error_msg = validate_password_strength(data.admin_password)
    if not is_valid:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=error_msg,
        )

    preset = get_preset(data.country)
    if data.country and not tax_id_matches(preset, data.clinic_tax_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid tax id format for {data.country} ({preset.tax_id_label})",
        )

    # No country → keep the historical defaults; an unknown country → GENERIC
    # (currency/timezone come from the client, which lets the user pick them).
    timezone = data.timezone or (preset.timezone if data.country else "Europe/Madrid")
    currency = data.currency or (preset.currency if data.country else "EUR")
    language = data.language or preset.language
    clinic_settings: dict = {"communication_language": language}
    if data.country:
        clinic_settings["country"] = data.country

    address = {
        key: value
        for key, value in {
            "country": data.country,
            "street": data.clinic_street,
            "city": data.clinic_city,
            "postal_code": data.clinic_postal_code,
        }.items()
        if value
    }
    clinic = Clinic(
        name=data.clinic_name,
        tax_id=data.clinic_tax_id,
        timezone=timezone,
        currency=currency,
        address=address,
        settings=clinic_settings,
    )
    db.add(clinic)
    await db.flush()

    user = User(
        email=data.admin_email,
        password_hash=hash_password(data.admin_password),
        first_name=data.admin_first_name,
        last_name=data.admin_last_name,
    )
    db.add(user)
    await db.flush()

    db.add(
        ClinicMembership(
            user_id=user.id,
            clinic_id=clinic.id,
            role="admin",
            role_id=await resolve_role_id(db, clinic.id, "admin"),
            is_professional=data.admin_is_professional,
        )
    )
    await db.commit()

    # Modules seed their defaults (catalog + VAT preset, invoice series,
    # cabinet, weekly hours) in their own sessions. Awaited so the clinic is
    # ready on first login; handler failures are logged, never raised.
    await event_bus.publish(
        EventType.CLINIC_CREATED,
        {
            "clinic_id": str(clinic.id),
            "country": data.country,
            "currency": currency,
            "timezone": timezone,
            "language": language,
            "vat_preset": preset.vat_preset,
            "created_by": str(user.id),
            "source": "setup",
        },
    )

    return await start_session(request, response, db, user, clinic.id)


@router.post(
    "/login",
    response_model=TokenResponse | MfaChallengeResponse,
    responses={202: {"model": MfaChallengeResponse}},
)
@limiter.limit("5/minute")
async def login(
    request: Request,
    response: Response,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse | MfaChallengeResponse:
    """Login and get access tokens."""
    # Find user by email
    result = await db.execute(
        select(User)
        .options(selectinload(User.memberships))
        .where(func.lower(User.email) == form_data.username.strip().lower())
        # Rows written before addresses were lowercased can differ only by
        # case; the exact spelling wins, then the oldest account.
        .order_by((User.email == form_data.username.strip()).desc(), User.created_at)
        .limit(1)
        .with_for_update(of=User)
        .execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()

    # Imported accounts carry a marker instead of a bcrypt hash until their
    # first access link.
    has_password = user is not None and user.password_hash.startswith("$2")
    password_hash = user.password_hash if has_password else unused_password_hash()
    if not verify_password(form_data.password, password_hash) or user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive",
        )

    return await _finish_primary_auth(request, response, db, user)


async def _finish_primary_auth(
    request: Request, response: Response, db: AsyncSession, user: User
) -> TokenResponse | MfaChallengeResponse:
    """Complete password or invite auth. The user row is already locked."""
    mfa = await mfa_status(db, user)
    if mfa.enabled or mfa.required:
        challenge = await new_challenge(db, user, "verify" if mfa.enabled else "required")
        await db.commit()
        if request.cookies.get(ACCESS_COOKIE) or request.cookies.get(REFRESH_COOKIE):
            clear_session_cookies(response)
        no_store(response)
        response.status_code = status.HTTP_202_ACCEPTED
        return challenge
    clinic_id = user.memberships[0].clinic_id if user.memberships else None
    return await start_session(request, response, db, user, clinic_id)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
async def logout(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> Response:
    """End the session: revoke the refresh family, clear the cookies.

    Best-effort and always 204 — an already-expired access token must
    still clear the cookies so the browser lands cleanly on /login. The
    family comes from the access token's ``fam`` claim or the refresh
    cookie; a bearer client may also pass ``{"refresh_token": …}`` in
    the body.
    """
    candidates: list[str] = []
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        candidates.append(auth_header[7:])
    # Both session cookies carry ``fam``; the refresh one still does once
    # the browser has dropped the expired access cookie (max-age).
    for name in (ACCESS_COOKIE, REFRESH_COOKIE):
        if request.cookies.get(name):
            candidates.append(request.cookies[name])
    try:
        body = await request.json()
        if isinstance(body, dict) and body.get("refresh_token"):
            candidates.append(str(body["refresh_token"]))
    except Exception:  # noqa: BLE001 — no/invalid body is fine here
        pass

    for token in candidates:
        try:
            payload = decode_token(token)
        except JWTError:
            continue
        fam = payload.get("fam")
        if fam:
            await revoke_family(db, UUID(fam))
    await db.commit()
    clear_session_cookies(response)
    return Response(status_code=status.HTTP_204_NO_CONTENT, headers=response.headers)


@router.post(
    "/refresh",
    response_model=AuthResponse,
    dependencies=[Depends(_resolve_refresh_rate_key)],
)
@limiter.limit("10/minute", key_func=_refresh_rate_key)
async def refresh_token(
    request: Request,
    response: Response,
    db: Annotated[AsyncSession, Depends(get_db)],
    data: TokenRefresh | None = None,
) -> AuthResponse:
    """Rotate the refresh token and mint a new access token (ADR 0023).

    The refresh token comes from the JSON body (bearer clients) or the
    ``dp_refresh`` cookie (browser). The presented token is
    revoked and replaced; presenting a revoked one burns its family.
    """
    presented = (data.refresh_token if data else None) or request.cookies.get(REFRESH_COOKIE)
    if not presented:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )
    try:
        user, new_refresh_token, family_id = await rotate_refresh_token(
            db,
            presented,
            user_agent=request.headers.get("user-agent"),
            client_ip=client_ip(request),
        )
    except RefreshTokenError as exc:
        await db.commit()  # persist a reuse-detection family revoke
        clear_session_cookies(response)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc))

    mfa = await mfa_status(db, user)
    if mfa.required and not mfa.enabled:
        await revoke_family(db, family_id)
        await db.commit()
        raise HTTPException(401, "mfa_login_required")

    # Fetch memberships with clinics for response
    memberships_result = await db.execute(
        select(ClinicMembership)
        .options(selectinload(ClinicMembership.clinic))
        .where(ClinicMembership.user_id == user.id)
    )
    memberships = memberships_result.scalars().all()

    clinics = [
        ClinicResponse(
            id=m.clinic.id,
            name=m.clinic.name,
            role=m.role,
        )
        for m in memberships
    ]

    # Get first clinic ID for token
    clinic_id = None
    if memberships:
        clinic_id = memberships[0].clinic_id

    # New access token bound to the same family; cookies re-set.
    access_token = create_access_token(
        user.id,
        clinic_id=clinic_id,
        token_version=user.token_version,
        family_id=family_id,
    )
    await db.commit()
    # The CSRF token is per family, not per access token: keep the one the
    # browser already holds so tabs that captured it before this refresh
    # (or browsers without the CookieStore API) keep passing the gate.
    set_session_cookies(
        response,
        access_token=access_token,
        refresh_token=new_refresh_token,
        csrf_token=request.cookies.get(CSRF_COOKIE) or new_csrf_token(),
        request=request,
    )

    return AuthResponse(
        access_token=access_token,
        refresh_token=new_refresh_token,
        user=UserResponse.model_validate(user),
        clinics=clinics,
    )


@router.get("/me", response_model=ApiResponse[MeResponse])
async def get_me(
    current_user: Annotated[User, Depends(get_current_user)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[MeResponse]:
    """Get current user info, clinics, and permissions."""
    # Fetch memberships with clinics
    result = await db.execute(
        select(ClinicMembership)
        .options(selectinload(ClinicMembership.clinic))
        .where(ClinicMembership.user_id == current_user.id)
    )
    memberships = result.scalars().all()

    clinics = [
        ClinicResponse(
            id=m.clinic.id,
            name=m.clinic.name,
            role=m.role,
        )
        for m in memberships
    ]

    # Compute effective permissions (use first clinic's role for MVP).
    # granted_permissions_for is flag-aware (DB when RBAC_FROM_DB is on,
    # static merged map otherwise) — one call covers both.
    permissions: list[str] = []
    if memberships:
        role = memberships[0].role
        clinic_id = memberships[0].clinic.id
        all_perms = module_registry.get_all_permissions() + CORE_PERMISSIONS
        role_perms = await granted_permissions_for(db, clinic_id, role)
        permissions = expand_permissions(role_perms, all_perms)

    return ApiResponse(
        data=MeResponse(
            user=UserResponse.model_validate(current_user),
            clinics=clinics,
            permissions=permissions,
        )
    )


@router.get("/users", response_model=PaginatedApiResponse[UserWithRoleResponse])
async def list_users(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.users.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PaginatedApiResponse[UserWithRoleResponse]:
    """List all users in the current clinic (admin only)."""
    # Fetch all memberships for this clinic with user data
    result = await db.execute(
        select(ClinicMembership, exists().where(UserMfaTotp.user_id == ClinicMembership.user_id))
        .options(selectinload(ClinicMembership.user))
        .where(ClinicMembership.clinic_id == ctx.clinic_id)
    )

    users = [
        UserWithRoleResponse(
            id=m.user.id,
            email=m.user.email,
            first_name=m.user.first_name,
            last_name=m.user.last_name,
            is_active=m.user.is_active,
            role=m.role,
            is_professional=m.is_professional,
            professional_id=m.user.professional_id,
            mfa_enabled=mfa_enabled,
            created_at=m.user.created_at.isoformat(),
        )
        for m, mfa_enabled in result
    ]

    return PaginatedApiResponse(
        data=users,
        total=len(users),
        page=1,
        page_size=len(users),
    )


@router.post(
    "/users", response_model=ApiResponse[UserResponse], status_code=status.HTTP_201_CREATED
)
async def create_user(
    data: UserCreate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.users.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[UserResponse]:
    """Create a new user (admin only)."""
    # Resolve the target clinic. A caller may only create a membership in
    # a clinic they administer themselves — otherwise an admin of clinic A
    # could mint an admin membership in clinic B by passing its id.
    clinic_id = data.clinic_id if data.clinic_id else ctx.clinic_id
    if clinic_id != ctx.clinic_id:
        caller_is_admin = await db.execute(
            select(ClinicMembership.id)
            .where(
                ClinicMembership.user_id == ctx.user_id,
                ClinicMembership.clinic_id == clinic_id,
                ClinicMembership.role == "admin",
            )
            .limit(1)
        )
        if caller_is_admin.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not administer the target clinic",
            )

    # Validate role (system role or a custom role owned by the target clinic).
    if not await _role_is_valid_for_clinic(db, clinic_id, data.role):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid role. Must be a system role ({', '.join(ROLES)}) or a custom role in this clinic.",
        )

    if clinic_id == ctx.clinic_id:
        await _refuse_admin_role_unless_admin(
            db, ctx, data.role, "Only an administrator can give this role"
        )

    # Validate password strength (when given). Without a password the
    # account gets an unusable random hash until an invite link is consumed.
    if data.password is not None:
        is_valid, error_msg = validate_password_strength(data.password)
        if not is_valid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=error_msg,
            )

    # Removing a member deletes the membership and keeps the account, so an
    # existing email is either a current member somewhere (409) or a person
    # removed from every clinic, who is restored here (#1068). An account that
    # still belongs to any clinic is never attached by email (#95).
    existing = await db.scalar(
        select(User)
        .options(selectinload(User.memberships))
        .where(func.lower(User.email) == data.email)
        .order_by(User.created_at)
        .limit(1)
        .with_for_update(of=User)
        .execution_options(populate_existing=True)
    )
    if existing is not None and existing.memberships:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    password_hash = hash_password(data.password or secrets.token_urlsafe(32))
    if existing is not None:
        # Restore the same account so its history stays joined. The old
        # password, invite links and sessions must not come back with it.
        user = existing
        user.password_hash = password_hash
        user.first_name = data.first_name
        user.last_name = data.last_name
        user.professional_id = data.professional_id
        user.is_active = True
        user.token_version += 1
        await revoke_all_for_user(db, user.id)
    else:
        user = User(
            email=data.email,
            password_hash=password_hash,
            first_name=data.first_name,
            last_name=data.last_name,
            professional_id=data.professional_id,
        )
        db.add(user)
        await db.flush()

    # Create clinic membership. Professional-ness defaults from the
    # role but is an independent axis — an admin can also practise.
    membership = ClinicMembership(
        user_id=user.id,
        clinic_id=clinic_id,
        role=data.role,
        role_id=await resolve_role_id(db, clinic_id, data.role),
        is_professional=(
            data.is_professional
            if data.is_professional is not None
            else data.role in PROFESSIONAL_ROLES
        ),
    )
    db.add(membership)
    await db.commit()

    return ApiResponse(data=UserResponse.model_validate(user))


@router.post("/users/{user_id}/invite-link", response_model=ApiResponse[InviteLinkResponse])
async def create_user_invite_link(
    user_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.users.write"))],
    __: Annotated[None, Depends(block_in_demo)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[InviteLinkResponse]:
    """Mint a one-time set-password token for a member of this clinic.

    Works for brand-new accounts (created without a password) and as an
    admin-driven password reset for existing ones. The link is a bearer
    secret: the client shows it once for the admin to copy / share. For a
    member of several clinics the caller must administer all of them.
    """
    result = await db.execute(
        select(User, ClinicMembership.role)
        .join(ClinicMembership, ClinicMembership.user_id == User.id)
        .where(User.id == user_id, ClinicMembership.clinic_id == ctx.clinic_id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    user, role = row
    await _refuse_unless_admin_of_all_clinics(db, ctx, user.id)
    if user.id != ctx.user_id:
        await _refuse_admin_role_unless_admin(
            db, ctx, role, "Only an administrator can create an access link for this user"
        )
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="User is inactive")

    token, expires_at = create_invite_token(user.id, token_version=user.token_version)
    return ApiResponse(data=InviteLinkResponse(token=token, expires_at=expires_at))


@router.post(
    "/set-password",
    response_model=TokenResponse | MfaChallengeResponse,
    responses={202: {"model": MfaChallengeResponse}},
)
@limiter.limit("10/hour")
async def set_password_from_invite(
    request: Request,
    response: Response,
    data: SetPasswordRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> TokenResponse | MfaChallengeResponse:
    """Consume an invite token: set the password and log the user in.

    Single use — bumping ``token_version`` invalidates the token (and any
    older session). Public endpoint, rate limited.
    """
    try:
        payload = decode_token(data.token)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired link"
        ) from None
    if payload.get("type") != "invite" or not payload.get("sub"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid link")

    # Lock the row and re-read it: two requests carrying the same token would
    # otherwise both read version N, both pass and both commit N+1. The one
    # that waits sees the bumped version and gets the "used link" answer.
    result = await db.execute(
        select(User)
        .options(selectinload(User.memberships))
        .where(User.id == UUID(payload["sub"]))
        .with_for_update(of=User)
        .execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()
    if user is None or not user.is_active or payload.get("token_version", 0) != user.token_version:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or used link")

    is_valid, error_msg = validate_password_strength(data.password)
    if not is_valid:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=error_msg)

    user.password_hash = hash_password(data.password)
    user.token_version += 1
    return await _finish_primary_auth(request, response, db, user)


async def _refuse_unless_admin_of_all_clinics(
    db: AsyncSession, ctx: ClinicContext, user_id: UUID
) -> None:
    """403 when a member of several clinics isn't administered in all of them.

    The account (login, name, active flag, password) is shared by every clinic
    the person works in, so one clinic can't change it alone: the caller must
    be admin in each, like the MFA reset. For staff of this clinic only, the
    route's permission is enough (custom roles, #556). Your own account is
    always yours to edit.
    """
    if user_id == ctx.user_id:
        return
    clinics = set(
        await db.scalars(
            select(ClinicMembership.clinic_id).where(ClinicMembership.user_id == user_id)
        )
    )
    if clinics == {ctx.clinic_id}:
        return
    administered = set(
        await db.scalars(
            select(ClinicMembership.clinic_id).where(
                ClinicMembership.user_id == ctx.user_id, ClinicMembership.role == "admin"
            )
        )
    )
    if clinics - administered:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only an administrator of all this user's clinics can change their account",
        )


async def _refuse_admin_role_unless_admin(
    db: AsyncSession, ctx: ClinicContext, role: str, detail: str
) -> None:
    """403 when ``role`` is an administrator role and the caller isn't an admin.

    A custom role counts as one when it holds every permission, or a user or
    role management permission the caller doesn't have. Every other role can be
    handed out with ``admin.users.write`` alone (#556).
    """
    if ctx.role == "admin":
        return
    is_admin_role = role == "admin" or "*" in await granted_permissions_for(db, ctx.clinic_id, role)
    for permission in ("admin.users.write", "admin.roles.write"):
        if is_admin_role:
            break
        is_admin_role = await has_permission_for(
            db, ctx.clinic_id, role, permission
        ) and not await has_permission_for(db, ctx.clinic_id, ctx.role, permission)
    if is_admin_role:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


async def _refuse_if_last_admin(db: AsyncSession, clinic_id: UUID, user_id: UUID) -> None:
    """400 when ``user_id`` is the clinic's only active admin.

    Called before demoting, deactivating or removing an admin. An admin can't
    target themselves, so this matters for a custom role holding
    ``admin.users.write`` (#556). An inactive admin can't log in, so they don't
    count as remaining.
    """
    remaining = await db.scalar(
        select(func.count())
        .select_from(ClinicMembership)
        .join(User, User.id == ClinicMembership.user_id)
        .where(
            ClinicMembership.clinic_id == clinic_id,
            ClinicMembership.role == "admin",
            ClinicMembership.user_id != user_id,
            User.is_active.is_(True),
        )
    )
    if not remaining:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This is the clinic's last admin: they can't be demoted, deactivated or removed",
        )


@router.put("/users/{user_id}", response_model=ApiResponse[UserWithRoleResponse])
async def update_user(
    user_id: UUID,
    data: UserUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.users.write"))],
    __: Annotated[None, Depends(block_in_demo)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[UserWithRoleResponse]:
    """Update a user in the current clinic (admin only).

    Role and ``is_professional`` belong to this clinic's membership. The other
    fields belong to the account: changing one on a member of several clinics
    needs an admin of all of them.
    """
    # Verify user belongs to this clinic
    result = await db.execute(
        select(ClinicMembership)
        .options(selectinload(ClinicMembership.user))
        .where(ClinicMembership.user_id == user_id)
        .where(ClinicMembership.clinic_id == ctx.clinic_id)
    )
    membership = result.scalar_one_or_none()

    if not membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found in this clinic",
        )

    user = membership.user

    # Resending an unchanged value is not a change to the account.
    account_changes = (
        any(
            getattr(data, field) is not None and getattr(data, field) != getattr(user, field)
            for field in ("first_name", "last_name", "is_active")
        )
        or (
            # Stored addresses can carry capitals (#840); the payload never does.
            data.email is not None and data.email != user.email.lower()
        )
        or (
            "professional_id" in data.model_fields_set
            and data.professional_id != user.professional_id
        )
    )
    if account_changes:
        await _refuse_unless_admin_of_all_clinics(db, ctx, user.id)

    # Prevent admin from deactivating themselves
    if data.is_active is False and user.id == ctx.user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot deactivate your own account",
        )

    # Validate role if provided (system role or a custom role in this clinic)
    if data.role is not None and not await _role_is_valid_for_clinic(db, ctx.clinic_id, data.role):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Invalid role. Must be a system role ({', '.join(ROLES)}) or a custom role in this clinic.",
        )

    if data.role is not None and data.role != membership.role:
        await _refuse_admin_role_unless_admin(
            db, ctx, data.role, "Only an administrator can give this role"
        )
    if data.email is not None and data.email != user.email.lower() and user.id != ctx.user_id:
        await _refuse_admin_role_unless_admin(
            db, ctx, membership.role, "Only an administrator can change this user's email"
        )

    # Check email uniqueness if changing email
    if data.email is not None and data.email != user.email:
        email_check = await db.execute(
            select(User.id).where(func.lower(User.email) == data.email, User.id != user.id).limit(1)
        )
        if email_check.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered",
            )
        user.email = data.email

    # Update user fields
    if data.first_name is not None:
        user.first_name = data.first_name
    if data.last_name is not None:
        user.last_name = data.last_name
    # Colegiado number lives on the account, like the name. Sending null or
    # "" clears it; leaving the field out keeps it.
    if "professional_id" in data.model_fields_set:
        user.professional_id = data.professional_id
    if data.is_active is not None:
        if data.is_active is False and user.is_active and membership.role == "admin":
            await _refuse_if_last_admin(db, ctx.clinic_id, user.id)
        user.is_active = data.is_active
        # Increment token version to invalidate existing tokens when deactivating
        if not data.is_active:
            user.token_version += 1

    # Update role in membership
    if data.role is not None and data.role != membership.role:
        # Prevent admins from demoting themselves out of the role.
        if user.id == ctx.user_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot change your own role",
            )
        if membership.role == "admin":
            await _refuse_if_last_admin(db, ctx.clinic_id, user.id)
        await _refuse_admin_role_unless_admin(
            db, ctx, membership.role, "Only an administrator can change this user's role"
        )
        membership.role = data.role
        membership.role_id = await resolve_role_id(db, membership.clinic_id, data.role)

    # Explicit flag wins; a role-only change re-derives it so switching
    # someone to dentist keeps them schedulable without a second click.
    if data.is_professional is not None:
        membership.is_professional = data.is_professional
    elif data.role is not None:
        membership.is_professional = data.role in PROFESSIONAL_ROLES

    await db.commit()
    await db.refresh(user)
    await db.refresh(membership)

    return ApiResponse(
        data=UserWithRoleResponse(
            id=user.id,
            email=user.email,
            first_name=user.first_name,
            last_name=user.last_name,
            is_active=user.is_active,
            role=membership.role,
            is_professional=membership.is_professional,
            professional_id=user.professional_id,
            mfa_enabled=await db.get(UserMfaTotp, user.id) is not None,
            created_at=user.created_at.isoformat(),
        )
    )


@router.get("/professionals", response_model=PaginatedApiResponse[ProfessionalResponse])
async def list_professionals(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("agenda.appointments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> PaginatedApiResponse[ProfessionalResponse]:
    """List professionals (members with ``is_professional``) in the current clinic."""
    # Professional-ness is a membership flag, not a role — an admin who
    # also practises shows up here too (defaults to true for
    # dentist/hygienist).
    result = await db.execute(
        select(ClinicMembership)
        .options(selectinload(ClinicMembership.user))
        .where(
            ClinicMembership.clinic_id == ctx.clinic_id,
            ClinicMembership.is_professional.is_(True),
        )
    )
    memberships = result.scalars().all()

    professionals = [
        ProfessionalResponse(
            id=m.user.id,
            email=m.user.email,
            first_name=m.user.first_name,
            last_name=m.user.last_name,
            role=m.role,
        )
        for m in memberships
        if m.user.is_active
    ]

    return PaginatedApiResponse(
        data=professionals,
        total=len(professionals),
        page=1,
        page_size=len(professionals),
    )


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.users.write"))],
    __: Annotated[None, Depends(block_in_demo)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> None:
    """Remove a user from the current clinic (admin only).

    This removes the clinic membership but does not delete the user account.
    Creating a user with the same email later restores the account (#1068).
    """
    # Prevent admin from removing themselves
    if user_id == ctx.user_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot remove yourself from the clinic",
        )

    # Verify user belongs to this clinic
    result = await db.execute(
        select(ClinicMembership)
        .where(ClinicMembership.user_id == user_id)
        .where(ClinicMembership.clinic_id == ctx.clinic_id)
    )
    membership = result.scalar_one_or_none()

    if not membership:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found in this clinic",
        )

    if membership.role == "admin":
        await _refuse_if_last_admin(db, ctx.clinic_id, user_id)

    await db.delete(membership)
    await db.commit()


# --- Clinic metadata (B.5: moved from clinical module) ------------------


@router.get("/clinics", response_model=PaginatedApiResponse[ClinicMetadataResponse])
async def list_user_clinics(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
) -> PaginatedApiResponse[ClinicMetadataResponse]:
    """List the caller's active clinic with full metadata + cabinets."""
    clinics = [ClinicMetadataResponse.model_validate(ctx.clinic)]
    return PaginatedApiResponse(
        data=clinics,
        total=len(clinics),
        page=1,
        page_size=len(clinics),
    )


@router.get("/clinics/{clinic_id}", response_model=ApiResponse[ClinicMetadataResponse])
async def get_clinic_metadata(
    clinic_id: UUID,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
) -> ApiResponse[ClinicMetadataResponse]:
    """Get clinic details."""
    if ctx.clinic_id != clinic_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied to this clinic",
        )
    return ApiResponse(data=ClinicMetadataResponse.model_validate(ctx.clinic))


@router.put("/clinics", response_model=ApiResponse[ClinicMetadataResponse])
async def update_clinic_metadata(
    data: ClinicMetadataUpdate,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.clinic.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[ClinicMetadataResponse]:
    """Update clinic info (admin only)."""
    clinic = ctx.clinic

    if data.name is not None:
        clinic.name = data.name
    if data.tax_id is not None:
        clinic.tax_id = data.tax_id
    if data.legal_name is not None:
        clinic.legal_name = data.legal_name or None
    # phone and email are nullable: an explicit null clears them, an absent
    # key leaves them alone (#1342).
    if data.phone is not None or "phone" in data.model_fields_set:
        clinic.phone = data.phone or None
    if data.email is not None or "email" in data.model_fields_set:
        clinic.email = data.email
    if data.address is not None:
        existing_address = clinic.address or {}
        new_address = data.address.model_dump(exclude_unset=True)
        # A key sent as null (or "") clears that line; absent keys and keys the
        # form does not edit (e.g. sdi_code, pec) are kept.
        merged = {**existing_address, **new_address}
        clinic.address = {
            k: v for k, v in merged.items() if not (k in new_address and v in (None, ""))
        }
        # ``settings.country`` (ISO2) is what billing hooks / verifactu read;
        # keep it in sync with the address country when it is a valid code.
        country = (new_address.get("country") or "").upper()
        if len(country) == 2 and country.isalpha():
            clinic.settings = {**(clinic.settings or {}), "country": country}
    if data.timezone is not None:
        clinic.timezone = data.timezone
    if data.currency is not None:
        clinic.currency = data.currency

    await db.commit()
    # Re-query with cabinets eagerly loaded so ClinicMetadataResponse
    # serialization doesn't trigger an async lazy load. The response
    # always returns the full metadata shape including cabinets.
    result = await db.execute(
        select(Clinic).where(Clinic.id == clinic.id).options(selectinload(Clinic.cabinets))
    )
    clinic = result.scalar_one()

    return ApiResponse(data=ClinicMetadataResponse.model_validate(clinic))


# ---------------------------------------------------------------------------
# Per-clinic settings (JSONB ``clinic.settings``).
#
# Module-specific settings live under namespaced keys so each module
# can read its own subset without colliding. The settings PATCH
# endpoint lives in core because ``Clinic`` is a core entity, but the
# accepted keys are validated against per-module schemas.
# ---------------------------------------------------------------------------


from pydantic import BaseModel, Field, field_validator  # noqa: E402

from app.core.utils.clinic_settings import (  # noqa: E402
    BUDGET_DAYS_MAX,
    BUDGET_DAYS_MIN,
    read_budget_days_setting,
)


class _BudgetSettingsPatch(BaseModel):
    """Subset of clinic.settings keys owned by the budget module.

    Every field is optional (omit it to leave the stored value alone) but
    none accepts an explicit ``null``: null has no meaning for these keys,
    and a stored null used to 500 the GET and stop the auto-close cron
    (#1276).
    """

    budget_expiry_days: int | None = Field(default=None, ge=BUDGET_DAYS_MIN, le=BUDGET_DAYS_MAX)
    plan_auto_close_days_after_expiry: int | None = Field(
        default=None, ge=BUDGET_DAYS_MIN, le=BUDGET_DAYS_MAX
    )
    budget_reminders_enabled: bool | None = None
    budget_public_auth_disabled: bool | None = None

    @field_validator("*", mode="before")
    @classmethod
    def _reject_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("must not be null; omit the field to keep the current value")
        return value


class _BudgetSettingsResponse(BaseModel):
    budget_expiry_days: int = 30
    plan_auto_close_days_after_expiry: int = 30
    budget_reminders_enabled: bool = False
    budget_public_auth_disabled: bool = False


def _read_budget_settings(raw: dict | None) -> _BudgetSettingsResponse:
    raw = raw or {}
    return _BudgetSettingsResponse(
        budget_expiry_days=read_budget_days_setting(raw, "budget_expiry_days", 30),
        plan_auto_close_days_after_expiry=read_budget_days_setting(
            raw, "plan_auto_close_days_after_expiry", 30
        ),
        budget_reminders_enabled=bool(raw.get("budget_reminders_enabled", False)),
        budget_public_auth_disabled=bool(raw.get("budget_public_auth_disabled", False)),
    )


@router.get(
    "/clinic/settings/budget",
    response_model=ApiResponse[_BudgetSettingsResponse],
)
async def get_budget_settings(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.clinic.read"))],
) -> ApiResponse[_BudgetSettingsResponse]:
    """Read the budget-related toggles from the clinic settings."""
    return ApiResponse(data=_read_budget_settings(ctx.clinic.settings))


@router.patch(
    "/clinic/settings/budget",
    response_model=ApiResponse[_BudgetSettingsResponse],
)
async def update_budget_settings(
    data: _BudgetSettingsPatch,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.clinic.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[_BudgetSettingsResponse]:
    """Update budget-related clinic settings (admin only)."""
    clinic = ctx.clinic
    current = dict(clinic.settings or {})
    payload = data.model_dump(exclude_unset=True)
    current.update(payload)
    clinic.settings = current
    await db.commit()
    await db.refresh(clinic)
    return ApiResponse(data=_read_budget_settings(clinic.settings))


# ---------------------------------------------------------------------------
# Communications settings (clinic-wide). Drives the language used for
# patient-facing pages (public budget link), email templates, and
# future SMS / WhatsApp messages.
# ---------------------------------------------------------------------------


class _CommunicationsSettingsPatch(BaseModel):
    language: str | None = Field(
        default=None, pattern="^(es|en|fr|pt|pt-BR|ta|te|hi|de|hu|pl|it|ar)$"
    )


class _CommunicationsSettingsResponse(BaseModel):
    language: str = "es"


def _read_communications_settings(raw: dict | None) -> _CommunicationsSettingsResponse:
    raw = raw or {}
    return _CommunicationsSettingsResponse(
        language=str(raw.get("communication_language", "es")),
    )


@router.get(
    "/clinic/settings/communications",
    response_model=ApiResponse[_CommunicationsSettingsResponse],
)
async def get_communications_settings(
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.clinic.read"))],
) -> ApiResponse[_CommunicationsSettingsResponse]:
    """Read the clinic-wide communications language."""
    return ApiResponse(data=_read_communications_settings(ctx.clinic.settings))


@router.patch(
    "/clinic/settings/communications",
    response_model=ApiResponse[_CommunicationsSettingsResponse],
)
async def update_communications_settings(
    data: _CommunicationsSettingsPatch,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.clinic.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[_CommunicationsSettingsResponse]:
    """Update the clinic-wide communications language.

    Persists under ``clinic.settings.communication_language``.
    """
    clinic = ctx.clinic
    current = dict(clinic.settings or {})
    if data.language is not None:
        current["communication_language"] = data.language
    clinic.settings = current
    await db.commit()
    await db.refresh(clinic)
    return ApiResponse(data=_read_communications_settings(clinic.settings))


# ---------------------------------------------------------------------------
# Onboarding state (clinic-wide). Step completion is *derived* client-side
# from real data (getting-started rules); only skip / dismiss / completion
# markers are stored, under ``clinic.settings.onboarding``.
# ---------------------------------------------------------------------------


class _OnboardingPatch(BaseModel):
    dismissed: bool | None = None
    completed: bool | None = None
    skip: list[str] | None = Field(default=None, max_length=50)
    unskip: list[str] | None = Field(default=None, max_length=50)
    reset: bool = False


class _OnboardingState(BaseModel):
    dismissed_at: datetime | None = None
    completed_at: datetime | None = None
    skipped: dict[str, datetime] = Field(default_factory=dict)


def _read_onboarding(raw: dict | None) -> _OnboardingState:
    return _OnboardingState.model_validate((raw or {}).get("onboarding") or {})


@router.patch("/clinic/settings/onboarding", response_model=ApiResponse[_OnboardingState])
async def update_onboarding_state(
    data: _OnboardingPatch,
    ctx: Annotated[ClinicContext, Depends(get_clinic_context)],
    _: Annotated[None, Depends(require_permission("admin.clinic.write"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> ApiResponse[_OnboardingState]:
    """Merge skip / dismiss / completion markers into ``settings.onboarding``."""
    clinic = ctx.clinic
    current = dict(clinic.settings or {})
    state = {} if data.reset else dict(current.get("onboarding") or {})
    now = datetime.now(UTC).isoformat()
    if data.dismissed is not None:
        state["dismissed_at"] = now if data.dismissed else None
    if data.completed is not None:
        state["completed_at"] = now if data.completed else None
    skipped = dict(state.get("skipped") or {})
    for rule_id in data.skip or []:
        skipped[rule_id] = now
    for rule_id in data.unskip or []:
        skipped.pop(rule_id, None)
    state["skipped"] = skipped
    current["onboarding"] = state
    clinic.settings = current
    await db.commit()
    await db.refresh(clinic)
    return ApiResponse(data=_read_onboarding(clinic.settings))
