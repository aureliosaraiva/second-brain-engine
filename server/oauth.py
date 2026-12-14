"""OAuth 2.1 for a server with one owner.

Clients that cannot send a fixed header (the web assistants) connect with the
standard MCP authorization flow: discovery, dynamic client registration,
authorization code with PKCE, refresh tokens. The protocol endpoints come from
the MCP SDK; this module is the storage behind them and the approval page.

There are no user accounts. The owner approves a client by typing the server's
access token (PERSONAL_OS_TOKEN) on the approval page; nothing is granted
without it. Anyone may register a client, which gives them nothing by itself.

State lives in <data dir>/oauth.json, private to the engine user. Access and
refresh tokens are stored as SHA-256 digests, never as issued. Pending requests
and authorization codes stay in memory: a restart only cancels approvals in
flight.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from mcp.server.auth.handlers.metadata import MetadataHandler, ProtectedResourceMetadataHandler
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.server.auth.routes import build_metadata, cors_middleware, create_auth_routes
from mcp.server.auth.settings import ClientRegistrationOptions, RevocationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken, ProtectedResourceMetadata
from pydantic import AnyHttpUrl, ConfigDict, TypeAdapter
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

import policy

ACCESS_TTL = 3600                 # one hour
REFRESH_TTL = 90 * 24 * 3600      # renewed at every use
CODE_TTL = 300
REQUEST_TTL = 600
MAX_CLIENTS = 200                 # registration is open: bound what it can store
UNAPPROVED_CLIENT_TTL = 24 * 3600
MAX_PENDING = 100
MAX_FAILURES = 5                  # wrong access token on the approval page...
FAILURE_WINDOW = 900              # ...within this many seconds locks the page

AS_METADATA_PATHS = (
    "/.well-known/oauth-authorization-server",
    "/.well-known/oauth-authorization-server/mcp",
    "/.well-known/openid-configuration",
)
RESOURCE_METADATA_PATHS = (
    "/.well-known/oauth-protected-resource/mcp",
    "/.well-known/oauth-protected-resource",
)
CONSENT_PATH = "/consent"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Provider:
    """Storage and decisions behind the SDK's authorization endpoints."""

    def __init__(self, public_url: str, owner_secret: str, path: Path):
        parsed = urlparse(public_url.strip())
        if parsed.scheme not in ("https", "http") or not parsed.netloc or parsed.path.strip("/") or parsed.query:
            raise ValueError("PERSONAL_OS_PUBLIC_URL must be the origin only, for example https://os.example.com")
        self.public = f"{parsed.scheme}://{parsed.netloc}"
        self.resource = self.public + "/mcp"
        self._secret = owner_secret.encode()
        self._path = Path(path)
        self._lock = threading.RLock()
        self._pending: dict[str, dict] = {}
        self._codes: dict[str, AuthorizationCode] = {}
        self._failures: list[float] = []
        self._state = self._load()

    # -- persistence ---------------------------------------------------------

    def _load(self) -> dict:
        try:
            state = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        for key in ("clients", "access", "refresh"):
            if not isinstance(state.get(key), dict):
                state[key] = {}
        return state

    def _save(self) -> None:
        now = time.time()
        for kind in ("access", "refresh"):
            self._state[kind] = {k: v for k, v in self._state[kind].items() if v["expires_at"] > now}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(self._state, handle)
        os.replace(temporary, self._path)

    # -- clients -------------------------------------------------------------

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        with self._lock:
            record = self._state["clients"].get(client_id)
        return OAuthClientInformationFull.model_validate(record["info"]) if record else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        with self._lock:
            clients = self._state["clients"]
            now = time.time()
            for client_id in [c for c, r in clients.items()
                              if not r.get("approved_at") and now - r["registered_at"] > UNAPPROVED_CLIENT_TTL]:
                del clients[client_id]
            if len(clients) >= MAX_CLIENTS:
                unapproved = sorted((r["registered_at"], c) for c, r in clients.items() if not r.get("approved_at"))
                if not unapproved:
                    from mcp.server.auth.provider import RegistrationError
                    raise RegistrationError("invalid_client_metadata", "this server accepts no more clients")
                del clients[unapproved[0][1]]
            clients[client_info.client_id] = {
                "info": client_info.model_dump(mode="json", exclude_none=True),
                "registered_at": now,
                "approved_at": None,
            }
            self._save()

    # -- authorization -------------------------------------------------------

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if params.resource and not self._is_this_server(params.resource):
            raise AuthorizeError("invalid_target", "the requested resource is not this server")
        with self._lock:
            now = time.time()
            self._pending = {k: v for k, v in self._pending.items() if v["expires_at"] > now}
            if len(self._pending) >= MAX_PENDING:
                raise AuthorizeError("temporarily_unavailable", "too many approvals in progress")
            request_id = secrets.token_urlsafe(32)
            self._pending[request_id] = {"client_id": client.client_id, "params": params, "expires_at": now + REQUEST_TTL}
        return f"{self.public}{CONSENT_PATH}?request={request_id}"

    def _is_this_server(self, resource: str) -> bool:
        parsed = urlparse(resource)
        return f"{parsed.scheme}://{parsed.netloc}".lower() == self.public.lower()

    async def load_authorization_code(self, client: OAuthClientInformationFull, authorization_code: str) -> AuthorizationCode | None:
        with self._lock:
            return self._codes.get(authorization_code)

    async def exchange_authorization_code(self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode) -> OAuthToken:
        with self._lock:
            if self._codes.pop(authorization_code.code, None) is None:  # single use
                from mcp.server.auth.provider import TokenError
                raise TokenError("invalid_grant", "authorization code does not exist")
            return self._issue(client.client_id, authorization_code.scopes, secrets.token_urlsafe(12))

    def _issue(self, client_id: str, scopes: list[str], grant: str) -> OAuthToken:
        now = int(time.time())
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        base = {"client_id": client_id, "scopes": scopes, "grant": grant}
        self._state["access"][_digest(access)] = {**base, "expires_at": now + ACCESS_TTL}
        self._state["refresh"][_digest(refresh)] = {**base, "expires_at": now + REFRESH_TTL}
        self._save()
        return OAuthToken(access_token=access, expires_in=ACCESS_TTL, refresh_token=refresh,
                          scope=" ".join(scopes) if scopes else None)

    def _drop_grant(self, grant: str) -> None:
        for kind in ("access", "refresh"):
            self._state[kind] = {k: v for k, v in self._state[kind].items() if v["grant"] != grant}

    async def load_refresh_token(self, client: OAuthClientInformationFull, refresh_token: str) -> RefreshToken | None:
        with self._lock:
            record = self._state["refresh"].get(_digest(refresh_token))
        if not record or record["expires_at"] <= time.time():
            return None
        return RefreshToken(token=refresh_token, client_id=record["client_id"], scopes=record["scopes"],
                            expires_at=int(record["expires_at"]), resource=self.resource)

    async def exchange_refresh_token(self, client: OAuthClientInformationFull, refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        with self._lock:
            record = self._state["refresh"].get(_digest(refresh_token.token))
            if not record:
                from mcp.server.auth.provider import TokenError
                raise TokenError("invalid_grant", "refresh token does not exist")
            grant = record["grant"]
            self._drop_grant(grant)  # rotation: the old pair stops working
            return self._issue(client.client_id, scopes, grant)

    async def load_access_token(self, token: str) -> AccessToken | None:
        with self._lock:
            record = self._state["access"].get(_digest(token))
        if not record or record["expires_at"] <= time.time():
            return None
        return AccessToken(token=token, client_id=record["client_id"], scopes=record["scopes"],
                           expires_at=int(record["expires_at"]), resource=self.resource)

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        kind = "access" if isinstance(token, AccessToken) else "refresh"
        with self._lock:
            record = self._state[kind].get(_digest(token.token))
            if record:
                self._drop_grant(record["grant"])
                self._save()

    def accepts(self, token: str) -> bool:
        """True when the bearer token is a valid access token issued here."""
        with self._lock:
            record = self._state["access"].get(_digest(token))
            return bool(record) and record["expires_at"] > time.time() and record["client_id"] in self._state["clients"]

    # -- the owner's view ----------------------------------------------------

    def connections(self) -> list[dict]:
        """Approved clients, for the owner. No secrets, no tokens."""
        with self._lock:
            now = time.time()
            return [
                {
                    "client_id": client_id,
                    "name": record["info"].get("client_name") or "",
                    "redirect_uris": record["info"].get("redirect_uris") or [],
                    "approved_at": int(record["approved_at"]),
                    "active": any(v["client_id"] == client_id and v["expires_at"] > now
                                  for v in self._state["refresh"].values()),
                }
                for client_id, record in self._state["clients"].items() if record.get("approved_at")
            ]

    def disconnect(self, client_id: str) -> bool:
        """Removes a client and every token issued to it."""
        with self._lock:
            if self._state["clients"].pop(client_id, None) is None:
                return False
            for kind in ("access", "refresh"):
                self._state[kind] = {k: v for k, v in self._state[kind].items() if v["client_id"] != client_id}
            self._save()
        policy.audit({"tool": "oauth_disconnect", "effect": "auth", "client": "owner", "outcome": "ok", "args": {}})
        return True

    # -- approval page -------------------------------------------------------

    def _locked(self) -> bool:
        now = time.time()
        self._failures = [t for t in self._failures if now - t < FAILURE_WINDOW]
        return len(self._failures) >= MAX_FAILURES

    async def consent(self, request: Request) -> Response:
        if request.method == "POST":
            form = await request.form()
            request_id, action, typed = (str(form.get(k) or "") for k in ("request", "action", "access_token"))
        else:
            request_id, action, typed = request.query_params.get("request", ""), "", ""
        with self._lock:
            pending = self._pending.get(request_id)
            if pending and pending["expires_at"] <= time.time():
                del self._pending[request_id]
                pending = None
            record = self._state["clients"].get(pending["client_id"]) if pending else None
        if not pending or not record:
            return _page("This approval request does not exist or has expired. Start the connection again from the assistant.", status=400)
        params: AuthorizationParams = pending["params"]
        name = record["info"].get("client_name") or "An unnamed client"
        redirect = str(params.redirect_uri)

        if request.method == "GET":
            return _page(_form(request_id, name, redirect))

        if action != "approve":
            with self._lock:
                self._pending.pop(request_id, None)
            self._audit(name, "denied")
            return _redirect(construct_redirect_uri(redirect, error="access_denied", state=params.state))

        with self._lock:
            if self._locked():
                self._audit(name, "locked")
                return _page("Too many wrong attempts. The approval page is locked for a few minutes.", status=429)
            if not hmac.compare_digest(typed.strip().encode(), self._secret):
                self._failures.append(time.time())
                self._audit(name, "wrong_token")
                return _page(_form(request_id, name, redirect, error="That is not the access token of this server."), status=403)
            self._pending.pop(request_id, None)
            code = secrets.token_urlsafe(32)
            now = time.time()
            self._codes = {k: v for k, v in self._codes.items() if v.expires_at > now}
            self._codes[code] = AuthorizationCode(
                code=code, scopes=params.scopes or [], expires_at=now + CODE_TTL, client_id=pending["client_id"],
                code_challenge=params.code_challenge, redirect_uri=params.redirect_uri,
                redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly, resource=self.resource,
            )
            record["approved_at"] = now
            self._save()
        self._audit(name, "approved")
        return _redirect(construct_redirect_uri(redirect, code=code, state=params.state))

    @staticmethod
    def _audit(name: str, outcome: str) -> None:
        policy.audit({"tool": "oauth_consent", "effect": "auth", "client": name[:80], "outcome": outcome, "args": {}})

    # -- wiring --------------------------------------------------------------

    def app(self) -> Starlette:
        # The issuer is compared as an exact string by clients (RFC 8414): keep it without a trailing slash.
        issuer = TypeAdapter(AnyHttpUrl, config=ConfigDict(url_preserve_empty_path=True)).validate_python(self.public)
        # The SDK's revocation endpoint demands a client secret, which public clients do not
        # have, so it is not offered. The owner removes a connection with /oauth/revoke.
        registration, revocation = ClientRegistrationOptions(enabled=True), RevocationOptions(enabled=False)
        routes = [route for route in create_auth_routes(self, issuer, client_registration_options=registration,
                                                        revocation_options=revocation)
                  if route.path not in AS_METADATA_PATHS]
        metadata = build_metadata(issuer, None, registration, revocation)
        # Public clients (PKCE, no secret) register with "none"; say so.
        metadata.token_endpoint_auth_methods_supported = ["none", "client_secret_post", "client_secret_basic"]
        resource = ProtectedResourceMetadata(resource=AnyHttpUrl(self.resource), authorization_servers=[issuer],
                                             resource_name="Personal OS")
        for paths, handler in ((AS_METADATA_PATHS, MetadataHandler(metadata).handle),
                               (RESOURCE_METADATA_PATHS, ProtectedResourceMetadataHandler(resource).handle)):
            for path in paths:
                routes.append(Route(path, endpoint=cors_middleware(handler, ["GET", "OPTIONS"]), methods=["GET", "OPTIONS"]))
        routes.append(Route(CONSENT_PATH, endpoint=self.consent, methods=["GET", "POST"]))
        return Starlette(routes=routes)

    @property
    def challenge(self) -> bytes:
        """WWW-Authenticate value that tells a client where to start (RFC 9728)."""
        return f'Bearer resource_metadata="{self.public}{RESOURCE_METADATA_PATHS[0]}"'.encode()


PUBLIC_PATHS = frozenset((*AS_METADATA_PATHS, *RESOURCE_METADATA_PATHS, CONSENT_PATH,
                          "/authorize", "/token", "/register"))

_HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
}


def _redirect(url: str) -> Response:
    return RedirectResponse(url=url, status_code=302, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _form(request_id: str, name: str, redirect: str, error: str = "") -> str:
    target = urlparse(redirect)
    where = target.netloc or f"{target.scheme}:"
    problem = f'<p class="error">{html.escape(error)}</p>' if error else ""
    return f"""
<p><strong>{html.escape(name)}</strong> is asking to connect to this Personal OS workspace
({html.escape(policy.workspace_name())}). It will be able to read the workspace and write to it,
within the server's rules.</p>
<p>After approval you are sent back to <strong>{html.escape(where)}</strong>. Approve only a
connection you started yourself, and only if that address belongs to the assistant you are using.</p>
{problem}
<form method="post" action="{CONSENT_PATH}" autocomplete="off">
<input type="hidden" name="request" value="{html.escape(request_id)}">
<label for="access_token">Access token of this server</label>
<input id="access_token" name="access_token" type="password" required autofocus>
<div class="actions">
<button name="action" value="approve" class="primary">Approve</button>
<button name="action" value="deny" formnovalidate>Deny</button>
</div>
</form>"""


def _page(body: str, status: int = 200) -> Response:
    if not body.lstrip().startswith("<"):
        body = f"<p>{html.escape(body)}</p>"
    document = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Personal OS: approve a connection</title>
<style>
:root {{ color-scheme: light dark; }}
body {{ font: 16px/1.5 system-ui, sans-serif; max-width: 30rem; margin: 3rem auto; padding: 0 1.25rem; }}
h1 {{ font-size: 1.25rem; }}
label {{ display: block; margin-top: 1.25rem; font-weight: 600; }}
input[type=password] {{ width: 100%; box-sizing: border-box; padding: .6rem; margin-top: .35rem; font: inherit; }}
.actions {{ margin-top: 1.25rem; display: flex; gap: .75rem; }}
button {{ font: inherit; padding: .55rem 1.1rem; cursor: pointer; }}
.primary {{ font-weight: 600; }}
.error {{ color: #b3261e; font-weight: 600; }}
</style></head><body><h1>Personal OS</h1>{body}</body></html>"""
    return HTMLResponse(document, status_code=status, headers=_HEADERS)
