#!/usr/bin/env python3
"""Tests for OAuth: discovery, registration, the approval page, tokens and revocation.

Offline and self-contained: the HTTP layer is driven in memory and a temporary
folder holds the state.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE / "compat" / ".claude" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

_TMP = tempfile.TemporaryDirectory()
_BASE = Path(_TMP.name).resolve()
(_BASE / "vault" / "workspace").mkdir(parents=True)
(_BASE / "vault" / "workspace" / "config.env").write_text("SECOND_BRAIN_PROFILE=pessoal\n")
os.environ["SECOND_BRAIN_ROOT"] = str(_BASE / "vault")
os.environ["SECOND_BRAIN_DATA_DIR"] = str(_BASE / "data")

from starlette.testclient import TestClient  # noqa: E402

import app as engine  # noqa: E402
import oauth  # noqa: E402

OWNER = "owner-token-with-more-than-24-characters"
PUBLIC = "https://os.test"
REDIRECT = "https://assistant.example/callback"
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


async def inner(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"inner"})


class OAuthCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.state = Path(self._dir.name) / "oauth.json"
        self.provider = oauth.Provider(PUBLIC, OWNER, self.state)
        self.http = TestClient(engine.BearerAuth(inner, OWNER, self.provider), base_url=PUBLIC, follow_redirects=False)

    def tearDown(self):
        self._dir.cleanup()

    # -- helpers -------------------------------------------------------------

    def register(self, name="Assistant", redirect=REDIRECT, method="none") -> dict:
        answer = self.http.post("/register", json={
            "client_name": name, "redirect_uris": [redirect], "token_endpoint_auth_method": method,
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
        })
        self.assertEqual(answer.status_code, 201, answer.text)
        return answer.json()

    def start(self, client: dict, **extra) -> str:
        """Runs /authorize and answers the approval request id."""
        params = {"client_id": client["client_id"], "redirect_uri": REDIRECT, "response_type": "code",
                  "code_challenge": CHALLENGE, "code_challenge_method": "S256", "state": "abc",
                  "resource": PUBLIC + "/mcp", **extra}
        answer = self.http.get("/authorize", params=params)
        self.assertEqual(answer.status_code, 302, answer.text)
        location = urlparse(answer.headers["location"])
        self.assertEqual(location.path, "/consent", answer.headers["location"])
        return parse_qs(location.query)["request"][0]

    def approve(self, request_id: str, token: str = OWNER, action: str = "approve"):
        return self.http.post("/consent", data={"request": request_id, "access_token": token, "action": action})

    def code(self, client: dict) -> str:
        answer = self.approve(self.start(client))
        self.assertEqual(answer.status_code, 302, answer.text)
        query = parse_qs(urlparse(answer.headers["location"]).query)
        self.assertEqual(query["state"], ["abc"])
        return query["code"][0]

    def exchange(self, client: dict, code: str, verifier: str = VERIFIER):
        return self.http.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
                                              "client_id": client["client_id"], "code_verifier": verifier})

    def connect(self, name="Assistant") -> tuple[dict, dict]:
        client = self.register(name)
        answer = self.exchange(client, self.code(client))
        self.assertEqual(answer.status_code, 200, answer.text)
        return client, answer.json()

    def call(self, token: str | None, path="/mcp"):
        return self.http.post(path, headers={"Authorization": f"Bearer {token}"} if token else {})

    # -- discovery -----------------------------------------------------------

    def test_metadata_describes_this_server(self):
        for path in oauth.AS_METADATA_PATHS:
            meta = self.http.get(path).json()
            self.assertEqual(meta["issuer"], PUBLIC)
            self.assertEqual(meta["authorization_endpoint"], PUBLIC + "/authorize")
            self.assertEqual(meta["token_endpoint"], PUBLIC + "/token")
            self.assertEqual(meta["registration_endpoint"], PUBLIC + "/register")
            self.assertEqual(meta["code_challenge_methods_supported"], ["S256"])
            self.assertIn("none", meta["token_endpoint_auth_methods_supported"])
        for path in oauth.RESOURCE_METADATA_PATHS:
            meta = self.http.get(path).json()
            self.assertEqual(meta["resource"], PUBLIC + "/mcp")
            self.assertEqual(meta["authorization_servers"], [PUBLIC])

    def test_unauthenticated_call_points_to_the_metadata(self):
        answer = self.call(None)
        self.assertEqual(answer.status_code, 401)
        self.assertEqual(answer.headers["www-authenticate"],
                         f'Bearer resource_metadata="{PUBLIC}/.well-known/oauth-protected-resource/mcp"')
        self.assertEqual(self.call("made-up-token").status_code, 401)

    def test_server_token_still_works(self):
        self.assertEqual(self.call(OWNER).text, "inner")
        self.assertEqual(self.http.get("/healthz").status_code, 200)

    def test_public_url_must_be_an_origin(self):
        for bad in ("os.test", "https://os.test/mcp", "ftp://os.test", "https://os.test/?a=1"):
            with self.assertRaises(ValueError, msg=bad):
                oauth.Provider(bad, OWNER, self.state)

    def test_without_provider_nothing_oauth_is_served(self):
        plain = TestClient(engine.BearerAuth(inner, OWNER), base_url=PUBLIC)
        self.assertEqual(plain.get("/.well-known/oauth-authorization-server").status_code, 401)
        answer = plain.post("/mcp")
        self.assertEqual(answer.status_code, 401)
        self.assertNotIn("www-authenticate", answer.headers)
        self.assertEqual(plain.get("/oauth/clients", headers={"Authorization": f"Bearer {OWNER}"}).status_code, 404)

    # -- the flow ------------------------------------------------------------

    def test_full_flow_gives_a_working_token(self):
        _, tokens = self.connect()
        self.assertEqual(tokens["token_type"], "Bearer")
        self.assertEqual(tokens["expires_in"], oauth.ACCESS_TTL)
        self.assertEqual(self.call(tokens["access_token"]).text, "inner")
        self.assertEqual(self.call(tokens["access_token"], "/upload").status_code, 400)  # reached the upload route

    def test_confidential_client_needs_its_secret(self):
        client = self.register(method="client_secret_post")
        code = self.code(client)
        self.assertEqual(self.exchange(client, code).status_code, 401)
        answer = self.http.post("/token", data={"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
                                                "client_id": client["client_id"], "client_secret": client["client_secret"],
                                                "code_verifier": VERIFIER})
        self.assertEqual(answer.status_code, 200, answer.text)

    def test_nothing_is_granted_without_the_owner_token(self):
        client = self.register()
        request_id = self.start(client)
        wrong = self.approve(request_id, "not-the-token")
        self.assertEqual(wrong.status_code, 403)
        self.assertNotIn("location", wrong.headers)
        self.assertIn("not the access token", wrong.text)
        self.assertEqual(self.provider.connections(), [])
        self.assertEqual(self.approve(request_id).status_code, 302)  # the same request can still be approved

    def test_deny_returns_access_denied(self):
        client = self.register()
        request_id = self.start(client)
        answer = self.approve(request_id, "", action="deny")
        query = parse_qs(urlparse(answer.headers["location"]).query)
        self.assertEqual((query["error"], query["state"]), (["access_denied"], ["abc"]))
        self.assertEqual(self.approve(request_id).status_code, 400)  # consumed

    def test_approval_page_locks_after_repeated_wrong_tokens(self):
        client = self.register()
        request_id = self.start(client)
        for _ in range(oauth.MAX_FAILURES):
            self.assertEqual(self.approve(request_id, "wrong").status_code, 403)
        self.assertEqual(self.approve(request_id, OWNER).status_code, 429)  # even the right one, while locked
        self.assertEqual(self.provider.connections(), [])

    def test_unknown_or_reused_request_is_refused(self):
        self.assertEqual(self.http.get("/consent", params={"request": "nope"}).status_code, 400)
        client = self.register()
        request_id = self.start(client)
        self.assertEqual(self.approve(request_id).status_code, 302)
        self.assertEqual(self.approve(request_id).status_code, 400)

    def test_page_escapes_the_client_name_and_shows_the_destination(self):
        client = self.register(name='<script>alert(1)</script>')
        page = self.http.get("/consent", params={"request": self.start(client)})
        self.assertEqual(page.status_code, 200)
        self.assertNotIn("<script>", page.text)
        self.assertIn("&lt;script&gt;", page.text)
        self.assertIn("assistant.example", page.text)
        self.assertEqual(page.headers["x-frame-options"], "DENY")
        self.assertEqual(page.headers["cache-control"], "no-store")

    def test_pkce_is_enforced_and_the_code_is_single_use(self):
        client = self.register()
        self.assertEqual(self.exchange(client, self.code(client), verifier="w" * 64).status_code, 400)
        code = self.code(client)
        self.assertEqual(self.exchange(client, code).status_code, 200)
        self.assertEqual(self.exchange(client, code).status_code, 400)
        missing = self.http.get("/authorize", params={"client_id": client["client_id"], "redirect_uri": REDIRECT,
                                                      "response_type": "code"})
        self.assertIn("error=invalid_request", missing.headers.get("location", ""))

    def test_code_belongs_to_the_client_that_asked(self):
        first, second = self.register("A"), self.register("B")
        self.assertEqual(self.exchange(second, self.code(first)).status_code, 400)

    def test_unregistered_redirect_and_foreign_resource_are_refused(self):
        client = self.register()
        answer = self.http.get("/authorize", params={"client_id": client["client_id"], "response_type": "code",
                                                     "redirect_uri": "https://evil.example/cb", "code_challenge": CHALLENGE})
        self.assertEqual(answer.status_code, 400)  # no redirect to an unregistered address
        answer = self.http.get("/authorize", params={"client_id": client["client_id"], "response_type": "code",
                                                     "redirect_uri": REDIRECT, "code_challenge": CHALLENGE,
                                                     "resource": "https://other.example/mcp"})
        self.assertIn("error=invalid_target", answer.headers["location"])

    # -- tokens --------------------------------------------------------------

    def refresh(self, client: dict, token: str):
        return self.http.post("/token", data={"grant_type": "refresh_token", "refresh_token": token,
                                              "client_id": client["client_id"]})

    def test_refresh_rotates_the_pair(self):
        client, old = self.connect()
        answer = self.refresh(client, old["refresh_token"])
        self.assertEqual(answer.status_code, 200, answer.text)
        new = answer.json()
        self.assertEqual(self.call(new["access_token"]).status_code, 200)
        self.assertEqual(self.call(old["access_token"]).status_code, 401)
        self.assertEqual(self.refresh(client, old["refresh_token"]).status_code, 400)

    def test_expired_access_token_is_refused(self):
        _, tokens = self.connect()
        for record in self.provider._state["access"].values():
            record["expires_at"] = 1
        self.assertEqual(self.call(tokens["access_token"]).status_code, 401)

    def test_state_file_is_private_and_holds_no_token(self):
        _, tokens = self.connect()
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o600)
        text = self.state.read_text()
        for secret in (tokens["access_token"], tokens["refresh_token"], OWNER):
            self.assertNotIn(secret, text)

    def test_tokens_survive_a_restart(self):
        _, tokens = self.connect()
        again = TestClient(engine.BearerAuth(inner, OWNER, oauth.Provider(PUBLIC, OWNER, self.state)), base_url=PUBLIC)
        self.assertEqual(again.post("/mcp", headers={"Authorization": f"Bearer {tokens['access_token']}"}).status_code, 200)

    def test_revocation_endpoint_is_not_offered(self):
        self.assertNotIn("revocation_endpoint", self.http.get(oauth.AS_METADATA_PATHS[0]).json())
        self.assertEqual(self.http.post("/revoke", data={"token": "x"}).status_code, 401)

    # -- the owner's view ----------------------------------------------------

    def test_owner_lists_and_removes_connections(self):
        client, tokens = self.connect("Assistant")
        self.register("Never approved")
        owner = {"Authorization": f"Bearer {OWNER}"}
        listed = self.http.get("/oauth/clients", headers=owner).json()
        self.assertEqual([(c["name"], c["active"]) for c in listed], [("Assistant", True)])
        self.assertNotIn("client_secret", json.dumps(listed))
        # An approved client cannot see or remove connections: only the server's own token can.
        as_client = {"Authorization": f"Bearer {tokens['access_token']}"}
        self.assertEqual(self.http.get("/oauth/clients", headers=as_client).status_code, 401)
        self.assertEqual(self.http.post("/oauth/revoke", params={"client_id": client["client_id"]}, headers=as_client).status_code, 401)
        self.assertEqual(self.http.post("/oauth/revoke", params={"client_id": client["client_id"]}, headers=owner).status_code, 200)
        self.assertEqual(self.call(tokens["access_token"]).status_code, 401)
        self.assertEqual(self.refresh(client, tokens["refresh_token"]).status_code, 401)  # the client is gone
        self.assertEqual(self.http.post("/oauth/revoke", params={"client_id": "nope"}, headers=owner).status_code, 404)

    def test_registration_is_bounded(self):
        original = oauth.MAX_CLIENTS
        oauth.MAX_CLIENTS = 3
        try:
            approved, _ = self.connect("Kept")
            for index in range(6):
                self.register(f"Noise {index}")
            clients = self.provider._state["clients"]
            self.assertLessEqual(len(clients), 3)
            self.assertIn(approved["client_id"], clients)  # an approved client is never evicted
        finally:
            oauth.MAX_CLIENTS = original


if __name__ == "__main__":
    unittest.main()
