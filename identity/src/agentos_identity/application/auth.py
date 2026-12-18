import hashlib
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import UUID, uuid4

from agentos_auth import Principal
from agentos_service_kit import ApiError

from agentos_identity.adapters.passwords import Passwords
from agentos_identity.adapters.ratelimit import LoginLimiter
from agentos_identity.adapters.store import IdentityStore, IdentityTx
from agentos_identity.domain.models import Membership, Session, User
from agentos_identity.domain.rules import (
    NotAMemberError,
    RefreshVerdict,
    judge_refresh,
    select_membership,
)
from agentos_identity.domain.tokens import access_claims

_log = logging.getLogger("agentos.identity.auth")


class TokenSigner(Protocol):
    def sign(self, claims: dict[str, Any]) -> str: ...


def utcnow() -> datetime:
    return datetime.now(UTC)


def refresh_digest(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _invalid_session() -> ApiError:
    return ApiError(401, "unauthenticated", "Your session is invalid or expired.")


@dataclass(frozen=True)
class IssuedTokens:
    access_token: str
    expires_in: int
    refresh_token: str | None
    session: Session
    user: User
    membership: Membership | None


@dataclass(frozen=True)
class Profile:
    user: User
    active: Membership | None
    memberships: list[Membership]
    session: Session


class AuthService:
    def __init__(
        self,
        store: IdentityStore,
        signer: TokenSigner,
        passwords: Passwords,
        limiter: LoginLimiter,
        *,
        access_ttl_seconds: int,
        session_ttl_seconds: int,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._store = store
        self._signer = signer
        self._passwords = passwords
        self._limiter = limiter
        self._access_ttl = access_ttl_seconds
        self._session_ttl = timedelta(seconds=session_ttl_seconds)
        self._clock = clock

    async def login(self, email: str, password: str, tenant_id: UUID | None) -> IssuedTokens:
        email = normalize_email(email)
        retry_after = self._limiter.retry_after(email)
        if retry_after is not None:
            raise ApiError(
                429,
                "rate_limited",
                "Too many sign-in attempts. Try again later.",
                headers={"Retry-After": str(retry_after)},
            )
        async with self._store.transaction() as tx:
            user = await tx.user_by_email(email)
        verified = await self._passwords.verify(user.password_hash if user else None, password)
        if user is None or not verified or user.disabled:
            self._limiter.failed(email)
            _log.info("sign-in rejected")
            raise ApiError(401, "unauthenticated", "The email or password is incorrect.")
        self._limiter.succeeded(email)
        now = self._clock()
        async with self._store.transaction() as tx:
            try:
                membership = select_membership(await tx.memberships(user.id), tenant_id)
            except NotAMemberError:
                raise ApiError(404, "not_found", "Tenant not found.") from None
            if self._passwords.needs_rehash(user.password_hash):
                rehashed = await self._passwords.hash_async(password)
                await tx.set_password_hash(user.id, rehashed, now)
            session = Session(
                id=uuid4(),
                user_id=user.id,
                tenant_id=membership.tenant_id if membership else None,
                expires_at=now + self._session_ttl,
                revoked_at=None,
            )
            await tx.create_session(session, now)
            refresh = await self._new_refresh_token(tx, session.id, now)
        _log.info("signed in", extra={"fields": {"session_id": str(session.id)}})
        return self._issue(user, membership, session, refresh, now)

    async def refresh(self, raw_token: str) -> IssuedTokens:
        now = self._clock()
        issued: IssuedTokens | None = None
        async with self._store.transaction() as tx:
            token = await tx.refresh_token_for_update(refresh_digest(raw_token))
            if token is None:
                raise _invalid_session()
            verdict = judge_refresh(token, now)
            if verdict is RefreshVerdict.REUSED:
                await tx.revoke_session(token.session.id, now, "refresh_reuse")
                _log.warning(
                    "refresh token reused; session family revoked",
                    extra={"fields": {"session_id": str(token.session.id)}},
                )
            elif verdict is RefreshVerdict.ROTATE:
                user = await tx.user(token.session.user_id)
                if user is None or user.disabled:
                    await tx.revoke_session(token.session.id, now, "user_disabled")
                else:
                    memberships = await tx.memberships(user.id)
                    membership = next(
                        (m for m in memberships if m.tenant_id == token.session.tenant_id),
                        memberships[0] if memberships else None,
                    )
                    await tx.mark_refresh_used(token.id, now)
                    tenant_id = membership.tenant_id if membership else None
                    await tx.set_session_tenant(token.session.id, tenant_id, now)
                    refresh = await self._new_refresh_token(tx, token.session.id, now)
                    session = Session(
                        id=token.session.id,
                        user_id=user.id,
                        tenant_id=tenant_id,
                        expires_at=token.session.expires_at,
                        revoked_at=None,
                    )
                    issued = self._issue(user, membership, session, refresh, now)
        if issued is None:
            raise _invalid_session()
        return issued

    async def logout(self, raw_refresh: str | None, principal: Principal | None) -> None:
        now = self._clock()
        async with self._store.transaction() as tx:
            session_id: UUID | None = None
            if raw_refresh:
                token = await tx.refresh_token_for_update(refresh_digest(raw_refresh))
                session_id = token.session.id if token else None
            if session_id is None and principal is not None and principal.kind == "user":
                session_id = principal.session_id
            if session_id is not None and await tx.revoke_session(session_id, now, "logout"):
                _log.info("signed out", extra={"fields": {"session_id": str(session_id)}})

    async def switch_tenant(self, principal: Principal, tenant_id: UUID) -> IssuedTokens:
        now = self._clock()
        async with self._store.transaction() as tx:
            session, user = await self._active(tx, principal, now)
            try:
                membership = select_membership(await tx.memberships(user.id), tenant_id)
            except NotAMemberError:
                raise ApiError(404, "not_found", "Tenant not found.") from None
            await tx.set_session_tenant(session.id, tenant_id, now)
        session = Session(session.id, session.user_id, tenant_id, session.expires_at, None)
        return self._issue(user, membership, session, None, now)

    async def profile(self, principal: Principal) -> Profile:
        now = self._clock()
        async with self._store.transaction() as tx:
            session, user = await self._active(tx, principal, now)
            memberships = await tx.memberships(user.id)
        active = next((m for m in memberships if m.tenant_id == principal.tenant_id), None)
        return Profile(user=user, active=active, memberships=memberships, session=session)

    async def _active(
        self, tx: IdentityTx, principal: Principal, now: datetime
    ) -> tuple[Session, User]:
        if principal.kind != "user":
            raise ApiError(403, "forbidden", "This endpoint is for signed-in users.")
        if principal.session_id is None:
            raise _invalid_session()
        session = await tx.session_for_update(principal.session_id)
        if session is None or session.user_id != principal.user_id or not session.active(now):
            raise _invalid_session()
        user = await tx.user(session.user_id)
        if user is None or user.disabled:
            raise _invalid_session()
        return session, user

    async def _new_refresh_token(self, tx: IdentityTx, session_id: UUID, now: datetime) -> str:
        raw = secrets.token_urlsafe(32)
        await tx.add_refresh_token(
            token_id=uuid4(), session_id=session_id, token_hash=refresh_digest(raw), now=now
        )
        return raw

    def _issue(
        self,
        user: User,
        membership: Membership | None,
        session: Session,
        refresh: str | None,
        now: datetime,
    ) -> IssuedTokens:
        claims = access_claims(
            user_id=user.id,
            tenant_id=membership.tenant_id if membership else None,
            role=membership.role if membership else None,
            platform_operator=user.platform_operator,
            session_id=session.id,
            issued_at=int(now.timestamp()),
            ttl_seconds=self._access_ttl,
            token_id=str(uuid4()),
        )
        return IssuedTokens(
            access_token=self._signer.sign(claims),
            expires_in=self._access_ttl,
            refresh_token=refresh,
            session=session,
            user=user,
            membership=membership,
        )
