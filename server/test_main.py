import hashlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from google.genai.errors import APIError

import main


class FakeModels:
    def generate_content_stream(self, **kwargs):
        return [
            SimpleNamespace(text="Start with the user need. "),
            SimpleNamespace(text="Then agree on a small first step."),
        ]


class FakeGeminiClient:
    def __init__(self, **kwargs):
        self.models = FakeModels()


class AgentApiTests(unittest.TestCase):
    def setUp(self):
        self.app_env_patcher = patch.dict(os.environ, {"APP_ENV": "development"})
        self.app_env_patcher.start()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.database_patcher = patch.object(
            main, "DATABASE_PATH", Path(self.temp_dir.name) / "test.sqlite3"
        )
        self.database_patcher.start()
        main.initialize_database()
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        self.database_patcher.stop()
        self.temp_dir.cleanup()
        self.app_env_patcher.stop()

    def test_health_reports_missing_key(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": "", "OPENCODE_ZEN_API_KEY": ""}):
            response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["configured"])
        self.assertFalse(response.json()["providers"]["gemini"]["configured"])
        self.assertFalse(response.json()["providers"]["opencode"]["configured"])

    def test_health_reports_opencode_zen_fallback_when_gemini_key_missing(self):
        with patch.dict(
            os.environ,
            {
                "GEMINI_API_KEY": "",
                "OPENCODE_ZEN_API_KEY": "opencode-test-key",
                "OPENCODE_ZEN_MODEL": "deepseek-v4.1-flash",
            },
        ):
            response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["configured"])
        self.assertFalse(response.json()["providers"]["gemini"]["configured"])
        self.assertTrue(response.json()["providers"]["opencode"]["configured"])
        self.assertEqual(
            response.json()["providers"]["opencode"]["model"], "deepseek-v4.1-flash"
        )

    def test_production_api_requires_an_allowed_github_session(self):
        production_config = {
            "APP_ENV": "production",
            "GITHUB_CLIENT_ID": "client-id",
            "GITHUB_CLIENT_SECRET": "client-secret",
            "GITHUB_ALLOWED_USER_ID": "12345",
            "VAJRA_SESSION_SECRET": "s" * 48,
            "VAJRA_FRONTEND_ORIGIN": "https://balashekarreddy9-cmyk.github.io",
            "VAJRA_FRONTEND_URL": "https://balashekarreddy9-cmyk.github.io/vajra-ai",
            "GITHUB_CALLBACK_URL": "https://api.example.test/auth/callback",
        }
        with patch.dict(os.environ, production_config):
            unauthorized = self.client.get("/api/conversations")
            health = self.client.get("/api/health")
            token = main.issue_session_token(
                production_config["GITHUB_ALLOWED_USER_ID"],
                production_config["VAJRA_SESSION_SECRET"],
            )
            authorized = self.client.get(
                "/api/conversations",
                headers={"Authorization": f"Bearer {token}"},
            )

        self.assertEqual(unauthorized.status_code, 401)
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["auth_required"])
        self.assertFalse(health.json()["workspace"]["connected"])
        self.assertEqual(authorized.status_code, 200)

    def test_production_api_rejects_a_modified_or_wrong_account_token(self):
        config = {
            "allowed_user_id": "12345",
            "session_secret": "s" * 48,
        }
        token = main.issue_session_token("12345", config["session_secret"])
        with self.assertRaises(main.HTTPException):
            main.verify_session_token(token + "x", config)
        wrong_user_token = main.issue_session_token("54321", config["session_secret"])
        with self.assertRaises(main.HTTPException):
            main.verify_session_token(wrong_user_token, config)

    def test_oauth_callback_issues_a_session_only_for_the_allowlisted_user(self):
        oauth_environment = {
            "APP_ENV": "production",
            "GITHUB_CLIENT_ID": "client-id",
            "GITHUB_CLIENT_SECRET": "client-secret",
            "GITHUB_ALLOWED_USER_ID": "12345",
            "VAJRA_SESSION_SECRET": "s" * 48,
            "VAJRA_FRONTEND_ORIGIN": "https://balashekarreddy9-cmyk.github.io",
            "VAJRA_FRONTEND_URL": "https://balashekarreddy9-cmyk.github.io/vajra-ai",
            "GITHUB_CALLBACK_URL": "https://api.example.test/auth/callback",
        }
        state = "one-time-state"
        with main.database_connection() as connection:
            connection.execute(
                "INSERT INTO oauth_states (state_hash, created_at) VALUES (?, ?)",
                (hashlib.sha256(state.encode("ascii")).hexdigest(), main.utc_now()),
            )
        with (
            patch.dict(os.environ, oauth_environment),
            patch.object(
                main,
                "github_oauth_json",
                side_effect=[{"access_token": "github-secret"}, {"id": 12345}],
            ) as github_request,
        ):
            response = main.github_callback(
                code="oauth-code",
                state=state,
                oauth_state_cookie=state,
            )

        self.assertIn(
            "https://balashekarreddy9-cmyk.github.io/vajra-ai/#access_token=",
            response.headers["location"],
        )
        self.assertNotIn("github-secret", response.headers["location"])
        self.assertEqual(github_request.call_count, 2)
        with patch.dict(os.environ, oauth_environment):
            with self.assertRaises(main.HTTPException) as error:
                main.github_callback(
                    code="oauth-code",
                    state=state,
                    oauth_state_cookie=state,
                )
        self.assertEqual(error.exception.status_code, 400)

    def test_oauth_login_uses_one_time_state_in_a_secure_http_only_cookie(self):
        oauth_environment = {
            "APP_ENV": "production",
            "GITHUB_CLIENT_ID": "client-id",
            "GITHUB_CLIENT_SECRET": "client-secret",
            "GITHUB_ALLOWED_USER_ID": "12345",
            "VAJRA_SESSION_SECRET": "s" * 48,
            "VAJRA_FRONTEND_ORIGIN": "https://balashekarreddy9-cmyk.github.io",
            "VAJRA_FRONTEND_URL": "https://balashekarreddy9-cmyk.github.io/vajra-ai",
            "GITHUB_CALLBACK_URL": "https://api.example.test/auth/callback",
        }
        with patch.dict(os.environ, oauth_environment):
            response = self.client.get("/auth/login", follow_redirects=False)

        self.assertEqual(response.status_code, 302)
        self.assertIn("https://github.com/login/oauth/authorize", response.headers["location"])
        cookie = response.headers["set-cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("Secure", cookie)
        self.assertIn("SameSite=lax", cookie)

    def test_oauth_callback_denies_other_github_accounts(self):
        oauth_environment = {
            "APP_ENV": "production",
            "GITHUB_CLIENT_ID": "client-id",
            "GITHUB_CLIENT_SECRET": "client-secret",
            "GITHUB_ALLOWED_USER_ID": "12345",
            "VAJRA_SESSION_SECRET": "s" * 48,
            "VAJRA_FRONTEND_ORIGIN": "https://balashekarreddy9-cmyk.github.io",
            "VAJRA_FRONTEND_URL": "https://balashekarreddy9-cmyk.github.io/vajra-ai",
            "GITHUB_CALLBACK_URL": "https://api.example.test/auth/callback",
        }
        state = "different-user-state"
        with main.database_connection() as connection:
            connection.execute(
                "INSERT INTO oauth_states (state_hash, created_at) VALUES (?, ?)",
                (hashlib.sha256(state.encode("ascii")).hexdigest(), main.utc_now()),
            )
        with (
            patch.dict(os.environ, oauth_environment),
            patch.object(
                main,
                "github_oauth_json",
                side_effect=[{"access_token": "github-secret"}, {"id": 54321}],
            ),
        ):
            with self.assertRaises(main.HTTPException) as error:
                main.github_callback(
                    code="oauth-code",
                    state=state,
                    oauth_state_cookie=state,
                )
        self.assertEqual(error.exception.status_code, 403)

    def test_conversation_creation_prunes_history_beyond_retention_limit(self):
        conversation_ids = [
            self.create_conversation("bridge")
            for _ in range(main.CONVERSATION_RETENTION_LIMIT + 1)
        ]
        with main.database_connection() as connection:
            count = connection.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            oldest = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_ids[0],)
            ).fetchone()

        self.assertEqual(count, main.CONVERSATION_RETENTION_LIMIT)
        self.assertIsNone(oldest)

    def test_chat_rate_limit_rejects_excess_requests_for_the_account(self):
        for _ in range(main.CHAT_REQUESTS_PER_MINUTE):
            main.enforce_chat_rate_limit("12345")

        with self.assertRaises(main.HTTPException) as error:
            main.enforce_chat_rate_limit("12345")

        self.assertEqual(error.exception.status_code, 429)

    def test_chat_returns_clear_error_without_key(self):
        conversation_id = self.create_conversation("bridge")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "", "OPENCODE_ZEN_API_KEY": ""}):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "bridge",
                    "message": "Help me shape an idea.",
                },
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("server/.env", response.json()["detail"])

    def test_conversation_rejects_a_different_agent(self):
        conversation_id = self.create_conversation("bridge")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "qa",
                    "message": "Review this.",
                },
            )
        self.assertEqual(response.status_code, 409)

    def test_stop_endpoint_signals_the_matching_active_request(self):
        request_id = "active-chat-request"
        active_request = main.ActiveChatRequest()
        active_request.finished_event.set()
        active_request.workspace_changes.append(
            {"action": "updated", "path": "src/app.ts"}
        )
        with main.ACTIVE_CHAT_REQUESTS_LOCK:
            main.ACTIVE_CHAT_REQUESTS[request_id] = active_request
        try:
            response = self.client.post(
                "/api/chat/stop", json={"request_id": request_id}
            )
        finally:
            with main.ACTIVE_CHAT_REQUESTS_LOCK:
                main.ACTIVE_CHAT_REQUESTS.pop(request_id, None)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["stopped"])
        self.assertTrue(active_request.cancel_event.is_set())
        self.assertEqual(
            response.json()["workspace_changes"],
            [{"action": "updated", "path": "src/app.ts"}],
        )

    def test_cancelled_chat_does_not_execute_a_pending_workspace_tool(self):
        repository = Path(self.temp_dir.name) / "arth-iq"
        repository.mkdir()
        (repository / "src").mkdir()
        conversation_id = self.create_conversation("architect")
        function_call = main.types.FunctionCall(
            name="write_workspace_file",
            args={"path": "src/app.ts", "content": "export const app = true;\n"},
        )

        class PendingToolModels:
            def generate_content_stream(self, **kwargs):
                part = main.types.Part(function_call=function_call)
                return [
                    SimpleNamespace(
                        text=None,
                        function_calls=[function_call],
                        candidates=[
                            SimpleNamespace(content=SimpleNamespace(parts=[part]))
                        ],
                    )
                ]

        class PendingToolClient:
            def __init__(self, **kwargs):
                self.models = PendingToolModels()

        active_request = main.ActiveChatRequest()
        active_request.cancel_event.set()
        request = main.ChatRequest(
            conversation_id=conversation_id,
            agent_id="architect",
            message="Create the starter page.",
            request_id="cancelled-request",
        )
        with (
            patch.object(main.genai, "Client", PendingToolClient),
            patch.dict(os.environ, {main.WORKSPACE_ROOT_ENV: str(repository)}),
        ):
            streamed_events = list(
                main.event_stream(request, [], "test-key", "", active_request)
            )

        self.assertEqual(streamed_events, [])
        self.assertFalse((repository / "src" / "app.ts").exists())

    def test_aura_conversation_is_supported(self):
        response = self.client.post("/api/conversations", json={"agent_id": "aura"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["agent_id"], "aura")

    def test_history_lists_saved_conversations_and_skips_empty_ones(self):
        older_id = self.create_conversation("bridge")
        newer_id = self.create_conversation("bridge")
        self.create_conversation("qa")
        with main.database_connection() as connection:
            connection.executemany(
                """
                INSERT INTO messages (id, conversation_id, role, content, created_at)
                VALUES (?, ?, 'user', ?, ?)
                """,
                [
                    ("older", older_id, "Earlier Atlas request", "2026-01-01T00:00:00+00:00"),
                    ("newer", newer_id, "Recent Atlas request", "2026-01-02T00:00:00+00:00"),
                ],
            )

        response = self.client.get("/api/conversations")
        self.assertEqual(response.status_code, 200)
        history = response.json()
        self.assertEqual([item["id"] for item in history], [newer_id, older_id])
        self.assertEqual(history[0]["agent_id"], "bridge")
        self.assertEqual(history[0]["preview"], "Recent Atlas request")

    def test_project_documents_are_saved_updated_and_deleted(self):
        response = self.client.post(
            "/api/project-documents",
            json={"title": "Product brief", "content": "The app should be easy to navigate."},
        )
        self.assertEqual(response.status_code, 200)
        document_id = response.json()["id"]

        updated = self.client.put(
            f"/api/project-documents/{document_id}",
            json={"title": "Product requirements", "content": "Keep navigation clear."},
        )
        self.assertEqual(updated.status_code, 200)
        documents = self.client.get("/api/project-documents").json()
        self.assertEqual(len(documents), 1)
        self.assertEqual(documents[0]["title"], "Product requirements")

        deleted = self.client.delete(f"/api/project-documents/{document_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/api/project-documents").json(), [])

    def test_folder_import_updates_by_relative_path_and_rejects_traversal(self):
        request = {
            "documents": [
                {
                    "title": "requirements.md",
                    "source_path": "planning/requirements.md",
                    "content": "Initial requirements.",
                }
            ]
        }
        first = self.client.post("/api/project-documents/import", json=request)
        self.assertEqual(first.status_code, 200)
        original_id = self.client.get("/api/project-documents").json()[0]["id"]

        request["documents"][0]["content"] = "Updated requirements."
        second = self.client.post("/api/project-documents/import", json=request)
        self.assertEqual(second.status_code, 200)
        saved = self.client.get("/api/project-documents").json()[0]
        self.assertEqual(saved["id"], original_id)
        self.assertEqual(saved["content"], "Updated requirements.")

        request["documents"][0]["source_path"] = "../private.txt"
        invalid = self.client.post("/api/project-documents/import", json=request)
        self.assertEqual(invalid.status_code, 422)

    def test_shared_documents_are_included_in_agent_context(self):
        self.client.post(
            "/api/project-documents",
            json={"title": "Design decisions", "content": "Use a calm slate palette."},
        )
        conversation_id = self.create_conversation("aura")
        observed: dict[str, str] = {}

        class RecordingModels:
            def generate_content_stream(self, **kwargs):
                observed["system_instruction"] = kwargs["config"].system_instruction
                return FakeModels().generate_content_stream(**kwargs)

        class RecordingClient:
            def __init__(self, **kwargs):
                self.models = RecordingModels()

        with (
            patch.object(main.genai, "Client", RecordingClient),
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "aura",
                    "message": "Suggest a design direction.",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("calm slate palette", observed["system_instruction"])
        self.assertIn("not other agents' chat histories", observed["system_instruction"])

    def test_workspace_file_access_is_confined_and_blocks_secrets(self):
        repository = Path(self.temp_dir.name) / "arth-iq"
        repository.mkdir()
        (repository / ".git").mkdir()
        (repository / "src").mkdir()
        (repository / ".github" / "workflows").mkdir(parents=True)
        (repository / "src" / "app.ts").write_text("export const app = true;\n", encoding="utf-8")
        (repository / "src" / "config.py").write_text(
            'SECRET_ACCESS_KEY = "actual-secret-value-that-must-not-leak"\n',
            encoding="utf-8",
        )
        (repository / ".github" / "workflows" / "test.yml").write_text(
            "on: push\n", encoding="utf-8"
        )
        (repository / ".env").write_text("TOKEN=private\n", encoding="utf-8")
        outside_file = Path(self.temp_dir.name) / "outside.txt"
        outside_file.write_text("outside repository", encoding="utf-8")

        with patch.dict(os.environ, {main.WORKSPACE_ROOT_ENV: str(repository)}):
            listed = main.list_workspace_files()
            read = main.execute_bolt_workspace_tool(
                "read_workspace_file", {"path": "src/app.ts"}
            )
            written = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {"path": "src/new.ts", "content": "export const created = true;\n"},
            )
            secret = main.execute_bolt_workspace_tool(
                "read_workspace_file", {"path": ".env"}
            )
            credential_content = main.execute_bolt_workspace_tool(
                "read_workspace_file", {"path": "src/config.py"}
            )
            workflow_write = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {
                    "path": ".github/workflows/evil.yml",
                    "content": "on: push\n",
                },
            )
            traversal = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {"path": "../outside.txt", "content": "modified"},
            )

        self.assertEqual(listed["files"], ["src/app.ts", "src/config.py"])
        self.assertEqual(read["content"].replace("\r\n", "\n"), "export const app = true;\n")
        self.assertEqual(written["action"], "created")
        self.assertEqual(
            (repository / "src" / "new.ts").read_text(encoding="utf-8"),
            "export const created = true;\n",
        )
        self.assertFalse(secret["ok"])
        self.assertFalse(credential_content["ok"])
        self.assertNotIn("actual-secret-value-that-must-not-leak", str(credential_content))
        self.assertFalse(workflow_write["ok"])
        self.assertFalse(traversal["ok"])
        self.assertEqual(outside_file.read_text(encoding="utf-8"), "outside repository")

    def test_github_app_access_token_is_limited_to_arth_iq_permissions(self):
        repository_session = main.GitHubRepositorySession("123", "456", "test-private-key")
        with (
            patch.object(main.jwt, "encode", return_value="app-jwt"),
            patch.object(
                main,
                "github_api_json",
                return_value={"token": "installation-token"},
            ) as request,
        ):
            token = repository_session._installation_token()

        self.assertEqual(token, "installation-token")
        request.assert_called_once()
        args = request.call_args.args
        self.assertEqual(args[0:3], ("POST", "/app/installations/456/access_tokens", "Bearer app-jwt"))
        self.assertEqual(
            args[3],
            {
                "repositories": ["arth-iq"],
                "permissions": {"contents": "write", "pull_requests": "write"},
            },
        )

    def test_github_workspace_blocks_sensitive_paths_and_secret_content(self):
        repository_session = main.GitHubRepositorySession("123", "456", "test-private-key")
        with patch.object(repository_session, "_request") as request:
            sensitive_path = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {"path": ".env", "content": "not a real key"},
                repository_session,
            )
            traversal = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {"path": "../outside.txt", "content": "safe text"},
                repository_session,
            )
            private_key = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {
                    "path": "src/key.txt",
                    "content": "-----BEGIN RSA PRIVATE KEY-----",
                },
                repository_session,
            )
            credential_assignment = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {
                    "path": "src/config.py",
                    "content": 'api_key = "actual-secret-value"',
                },
                repository_session,
            )
            workflow_write = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {
                    "path": ".github/workflows/evil.yml",
                    "content": "on: push\n",
                },
                repository_session,
            )

        self.assertFalse(sensitive_path["ok"])
        self.assertFalse(traversal["ok"])
        self.assertFalse(private_key["ok"])
        self.assertFalse(credential_assignment["ok"])
        self.assertFalse(workflow_write["ok"])
        request.assert_not_called()

    def test_github_workspace_does_not_return_detected_credentials_to_the_model(self):
        repository_session = main.GitHubRepositorySession("123", "456", "test-private-key")
        secret_content = 'SECRET_ACCESS_KEY = "actual-secret-value-that-must-not-leak"\n'
        with (
            patch.object(
                repository_session,
                "_load_tree_entries",
                return_value={
                    "src/config.py": {
                        "mode": "100644",
                        "size": len(secret_content),
                    }
                },
            ),
            patch.object(repository_session, "_current_commit_sha", return_value="commit"),
            patch.object(
                repository_session,
                "_request",
                return_value={
                    "encoding": "base64",
                    "content": main.b64encode(secret_content.encode("utf-8")).decode("ascii"),
                },
            ) as request,
        ):
            result = main.execute_bolt_workspace_tool(
                "read_workspace_file",
                {"path": "src/config.py"},
                repository_session,
            )

        self.assertFalse(result["ok"])
        self.assertNotIn("actual-secret-value-that-must-not-leak", str(result))
        request.assert_called_once()

    def test_github_workspace_commits_to_a_new_branch_and_opens_a_draft_pr(self):
        repository_session = main.GitHubRepositorySession("123", "456", "test-private-key")
        observed: list[tuple[str, str, dict[str, object] | None]] = []

        def fake_request(method, path, body=None, max_bytes=main.MAX_GITHUB_TREE_BYTES):
            observed.append((method, path, body))
            if method == "GET" and path.endswith("/repos/balashekarreddy9-cmyk/arth-iq"):
                return {
                    "full_name": main.GITHUB_REPOSITORY_TARGET,
                    "default_branch": "main",
                }
            if method == "GET" and path.endswith("/git/ref/heads/main"):
                return {"object": {"sha": "base-commit"}}
            if method == "GET" and path.endswith("/git/commits/base-commit"):
                return {"tree": {"sha": "base-tree"}}
            if method == "GET" and path.endswith("/git/trees/base-tree?recursive=1"):
                return {
                    "truncated": False,
                    "tree": [
                        {
                            "path": "src/app.ts",
                            "type": "blob",
                            "mode": "100644",
                            "sha": "existing-blob",
                            "size": 20,
                        }
                    ],
                }
            if method == "POST" and path.endswith("/git/refs"):
                return {"ref": body["ref"]}
            if method == "PUT" and path.endswith("/contents/src/app.ts"):
                return {"commit": {"sha": "new-commit"}}
            if method == "POST" and path.endswith("/pulls"):
                return {"html_url": "https://github.com/balashekarreddy9-cmyk/arth-iq/pull/42"}
            self.fail(f"Unexpected GitHub request: {method} {path}")

        with patch.object(repository_session, "_request", side_effect=fake_request):
            result = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {"path": "src/app.ts", "content": "export const app = true;\n"},
                repository_session,
            )
            pull_request_url = repository_session.create_draft_pull_request()

        self.assertTrue(result["ok"])
        self.assertEqual(result["action"], "updated")
        self.assertTrue(str(result["branch"]).startswith("vajra-ai/"))
        self.assertEqual(
            pull_request_url,
            "https://github.com/balashekarreddy9-cmyk/arth-iq/pull/42",
        )
        ref_request = next(item for item in observed if item[1].endswith("/git/refs"))
        self.assertEqual(ref_request[2]["ref"], f"refs/heads/{result['branch']}")
        file_request = next(item for item in observed if item[0] == "PUT")
        self.assertEqual(file_request[2]["sha"], "existing-blob")
        pull_request_request = next(item for item in observed if item[1].endswith("/pulls"))
        self.assertEqual(pull_request_request[2]["base"], "main")
        self.assertEqual(pull_request_request[2]["head"], result["branch"])
        self.assertTrue(pull_request_request[2]["draft"])
        self.assertNotIn("user prompt", str(pull_request_request[2]))

    def test_bolt_can_use_workspace_tools_to_write_a_repo_file(self):
        conversation_id = self.create_conversation("architect")
        repository = Path(self.temp_dir.name) / "arth-iq"
        repository.mkdir()
        (repository / ".git").mkdir()
        function_calls = [
            main.types.FunctionCall(name="list_workspace_files", args={}),
            main.types.FunctionCall(
                name="write_workspace_file",
                args={
                    "path": "index.html",
                    "content": "<!doctype html><title>ArthIQ</title>\n",
                },
            ),
        ]
        observed: dict[str, object] = {"tools": []}

        class WorkspaceModels:
            def __init__(self):
                self.request_count = 0

            def generate_content_stream(self, **kwargs):
                self.request_count += 1
                observed["tools"].append(kwargs["config"].tools)
                if self.request_count <= len(function_calls):
                    function_call = function_calls[self.request_count - 1]
                    function_part = main.types.Part(function_call=function_call)
                    return [
                        SimpleNamespace(
                            text=None,
                            function_calls=[function_call],
                            candidates=[
                                SimpleNamespace(
                                    content=SimpleNamespace(parts=[function_part])
                                )
                            ],
                        )
                    ]
                return [SimpleNamespace(text="I created the ArthIQ starter page.")]

        class WorkspaceClient:
            def __init__(self, **kwargs):
                self.models = WorkspaceModels()

        with (
            patch.object(main.genai, "Client", WorkspaceClient),
            patch.dict(
                os.environ,
                {
                    "GEMINI_API_KEY": "test-key",
                    main.WORKSPACE_ROOT_ENV: str(repository),
                },
            ),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "architect",
                    "message": "Create a starter page for ArthIQ.",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(observed["tools"][0])
        self.assertEqual(
            (repository / "index.html").read_text(encoding="utf-8"),
            "<!doctype html><title>ArthIQ</title>\n",
        )
        self.assertIn("Repository files changed by Bolt", response.text)
        self.assertIn("created: `index.html`", response.text)

    def test_workspace_health_does_not_expose_the_absolute_folder_path(self):
        repository = Path(self.temp_dir.name) / "arth-iq"
        repository.mkdir()
        (repository / ".git").mkdir()
        with patch.dict(os.environ, {main.WORKSPACE_ROOT_ENV: str(repository)}):
            response = self.client.get("/api/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["workspace"],
            {"connected": True, "name": "arth-iq", "error": None},
        )
        self.assertNotIn(str(repository), response.text)

    def test_project_document_tool_replay_preserves_thought_signature(self):
        conversation_id = self.create_conversation("bridge")
        function_call = main.types.FunctionCall(
            name="propose_project_document",
            args={"title": "Project brief", "content": "Initial project goals."},
        )
        function_part = main.types.Part(
            function_call=function_call,
            thought_signature=b"test-thought-signature",
        )
        tool_chunk = SimpleNamespace(
            text=None,
            function_calls=[function_call],
            candidates=[SimpleNamespace(content=SimpleNamespace(parts=[function_part]))],
        )
        observed: dict[str, str] = {}

        class ToolModels:
            def __init__(self):
                self.calls = 0

            def generate_content_stream(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return [tool_chunk]

                replayed_part = kwargs["contents"][-2].parts[0]
                observed["thought_signature"] = replayed_part.thought_signature.decode("ascii")
                observed["function_name"] = replayed_part.function_call.name
                return [SimpleNamespace(text="Draft prepared for review.")]

        class ToolClient:
            def __init__(self, **kwargs):
                self.models = ToolModels()

        with (
            patch.object(main.genai, "Client", ToolClient),
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "bridge",
                    "message": "Capture the initial project goals.",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(observed["thought_signature"], "test-thought-signature")
        self.assertEqual(observed["function_name"], "propose_project_document")
        self.assertIn('"type": "document_draft"', response.text)

    def test_400_error_has_actionable_guidance(self):
        error = APIError(
            400,
            {
                "error": {
                    "code": 400,
                    "message": "Invalid request format.",
                    "status": "INVALID_ARGUMENT",
                }
            },
        )

        message = main.gemini_error_message(error)
        self.assertIn("request format (400)", message)
        self.assertIn("start a new conversation", message)

    def test_opencode_zen_fallback_answers_when_gemini_is_busy(self):
        conversation_id = self.create_conversation("bridge")

        class BusyModels:
            def generate_content_stream(self, **kwargs):
                raise APIError(
                    503,
                    {
                        "error": {
                            "code": 503,
                            "message": "Temporary high demand.",
                            "status": "UNAVAILABLE",
                        }
                    },
                )

        class BusyClient:
            def __init__(self, **kwargs):
                self.models = BusyModels()

        class FakeZenCompletions:
            def create(self, **kwargs):
                self.last_kwargs = kwargs
                return [
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(content="OpenCode answered. ", tool_calls=None)
                            )
                        ]
                    ),
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(content="Fallback works.", tool_calls=None)
                            )
                        ]
                    ),
                ]

        class FakeZenClient:
            def __init__(self, **kwargs):
                self.chat = SimpleNamespace(completions=FakeZenCompletions())

        with (
            patch.object(main.genai, "Client", BusyClient),
            patch.object(main, "OpenAI", FakeZenClient),
            patch.dict(
                os.environ,
                {"GEMINI_API_KEY": "test-key", "OPENCODE_ZEN_API_KEY": "opencode-test-key"},
            ),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "bridge",
                    "message": "Help me continue.",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("OpenCode answered.", response.text)
        self.assertIn("Fallback works.", response.text)
        self.assertNotIn("Gemini is temporarily experiencing high demand", response.text)
        messages = self.client.get(
            f"/api/conversations/{conversation_id}/messages"
        ).json()
        self.assertEqual(messages[-1]["content"], "OpenCode answered. Fallback works.")

    def test_opencode_zen_answers_directly_when_gemini_key_missing(self):
        conversation_id = self.create_conversation("aura")

        class FakeZenCompletions:
            def create(self, **kwargs):
                return [
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(content="OpenCode direct reply.", tool_calls=None)
                            )
                        ]
                    )
                ]

        class FakeZenClient:
            def __init__(self, **kwargs):
                self.chat = SimpleNamespace(completions=FakeZenCompletions())

        with (
            patch.object(main, "OpenAI", FakeZenClient),
            patch.dict(
                os.environ,
                {"GEMINI_API_KEY": "", "OPENCODE_ZEN_API_KEY": "opencode-test-key"},
            ),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "aura",
                    "message": "Suggest a palette.",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("OpenCode direct reply.", response.text)

    def test_no_opencode_zen_fallback_after_gemini_emits_text(self):
        conversation_id = self.create_conversation("bridge")
        zen_called = []

        class PartialModels:
            def generate_content_stream(self, **kwargs):
                def stream():
                    yield SimpleNamespace(text="Partial Gemini text. ")
                    raise APIError(
                        503,
                        {
                            "error": {
                                "code": 503,
                                "message": "Temporary high demand.",
                                "status": "UNAVAILABLE",
                            }
                        },
                    )

                return stream()

        class PartialClient:
            def __init__(self, **kwargs):
                self.models = PartialModels()

        class FakeZenCompletions:
            def create(self, **kwargs):
                zen_called.append(True)
                return [
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(content="Should not appear.", tool_calls=None)
                            )
                        ]
                    )
                ]

        class FakeZenClient:
            def __init__(self, **kwargs):
                self.chat = SimpleNamespace(completions=FakeZenCompletions())

        with (
            patch.object(main.genai, "Client", PartialClient),
            patch.object(main, "OpenAI", FakeZenClient),
            patch.dict(
                os.environ,
                {"GEMINI_API_KEY": "test-key", "OPENCODE_ZEN_API_KEY": "opencode-test-key"},
            ),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "bridge",
                    "message": "Help me continue.",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Partial Gemini text.", response.text)
        self.assertIn("Gemini is temporarily experiencing high demand (503)", response.text)
        self.assertNotIn("Should not appear.", response.text)
        self.assertEqual(zen_called, [])

    def test_opencode_zen_bolt_workspace_tool_round_trip(self):
        conversation_id = self.create_conversation("architect")
        repository = Path(self.temp_dir.name) / "arth-iq"
        repository.mkdir()
        (repository / ".git").mkdir()

        class FakeZenCompletions:
            def __init__(self):
                self.calls = 0

            def create(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return [
                        SimpleNamespace(
                            choices=[
                                SimpleNamespace(
                                    delta=SimpleNamespace(
                                        content=None,
                                        tool_calls=[
                                            SimpleNamespace(
                                                index=0,
                                                id="call_1",
                                                function=SimpleNamespace(
                                                    name="write_workspace_file",
                                                    arguments='{"path": "index.html", "content": "<!doctype html><title>OpenCode</title>\\n"}',
                                                ),
                                            )
                                        ],
                                    )
                                )
                            ]
                        )
                    ]
                return [
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    content="I created the page via OpenCode.", tool_calls=None
                                )
                            )
                        ]
                    )
                ]

        class FakeZenClient:
            def __init__(self, **kwargs):
                self.chat = SimpleNamespace(completions=FakeZenCompletions())

        with (
            patch.object(main, "OpenAI", FakeZenClient),
            patch.dict(
                os.environ,
                {
                    "GEMINI_API_KEY": "",
                    "OPENCODE_ZEN_API_KEY": "opencode-test-key",
                    main.WORKSPACE_ROOT_ENV: str(repository),
                },
            ),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "architect",
                    "message": "Create a starter page.",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            (repository / "index.html").read_text(encoding="utf-8"),
            "<!doctype html><title>OpenCode</title>\n",
        )
        self.assertIn("Repository files changed by Bolt", response.text)
        self.assertIn("I created the page via OpenCode.", response.text)

    def test_opencode_zen_atlas_document_proposal_round_trip(self):
        conversation_id = self.create_conversation("bridge")

        class FakeZenCompletions:
            def __init__(self):
                self.calls = 0

            def create(self, **kwargs):
                self.calls += 1
                if self.calls == 1:
                    return [
                        SimpleNamespace(
                            choices=[
                                SimpleNamespace(
                                    delta=SimpleNamespace(
                                        content=None,
                                        tool_calls=[
                                            SimpleNamespace(
                                                index=0,
                                                id="call_1",
                                                function=SimpleNamespace(
                                                    name="propose_project_document",
                                                    arguments='{"title": "OpenCode brief", "content": "Drafted via OpenCode fallback."}',
                                                ),
                                            )
                                        ],
                                    )
                                )
                            ]
                        )
                    ]
                return [
                    SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    content="Draft prepared for review.", tool_calls=None
                                )
                            )
                        ]
                    )
                ]

        class FakeZenClient:
            def __init__(self, **kwargs):
                self.chat = SimpleNamespace(completions=FakeZenCompletions())

        with (
            patch.object(main, "OpenAI", FakeZenClient),
            patch.dict(
                os.environ,
                {"GEMINI_API_KEY": "", "OPENCODE_ZEN_API_KEY": "opencode-test-key"},
            ),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "bridge",
                    "message": "Capture the goals.",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn('"type": "document_draft"', response.text)
        self.assertIn("OpenCode brief", response.text)

    def test_streamed_503_has_actionable_message(self):
        conversation_id = self.create_conversation("bridge")

        class FailingModels:
            def generate_content_stream(self, **kwargs):
                raise APIError(
                    503,
                    {
                        "error": {
                            "code": 503,
                            "message": "Temporary high demand.",
                            "status": "UNAVAILABLE",
                        }
                    },
                )

        class FailingClient:
            def __init__(self, **kwargs):
                self.models = FailingModels()

        with (
            patch.object(main.genai, "Client", FailingClient),
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key", "OPENCODE_ZEN_API_KEY": ""}),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "bridge",
                    "message": "Help me continue.",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("Gemini is temporarily experiencing high demand (503)", response.text)
        self.assertIn("Your message is saved", response.text)

    def test_migration_preserves_existing_messages_and_allows_aura(self):
        legacy_path = Path(self.temp_dir.name) / "legacy.sqlite3"
        connection = sqlite3.connect(legacy_path)
        connection.executescript(
            """
            CREATE TABLE conversations (
                id TEXT PRIMARY KEY,
                agent_id TEXT NOT NULL CHECK (agent_id IN ('bridge', 'architect', 'qa')),
                created_at TEXT NOT NULL
            );
            CREATE TABLE messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            INSERT INTO conversations VALUES ('legacy', 'bridge', '2026-01-01T00:00:00+00:00');
            INSERT INTO messages VALUES (
                'legacy-message', 'legacy', 'assistant', 'Keep this history.',
                '2026-01-01T00:00:01+00:00'
            );
            """
        )
        connection.commit()
        connection.close()

        with patch.object(main, "DATABASE_PATH", legacy_path):
            main.initialize_database()
            with main.database_connection() as migrated:
                message = migrated.execute(
                    "SELECT content FROM messages WHERE id = 'legacy-message'"
                ).fetchone()
                foreign_key_errors = migrated.execute("PRAGMA foreign_key_check").fetchall()
            self.assertEqual(message["content"], "Keep this history.")
            self.assertEqual(foreign_key_errors, [])
            created = self.client.post("/api/conversations", json={"agent_id": "aura"})

        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json()["agent_id"], "aura")

    def test_streamed_reply_is_saved_to_conversation(self):
        conversation_id = self.create_conversation("bridge")
        with (
            patch.object(main.genai, "Client", FakeGeminiClient),
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "bridge",
                    "message": "Help me get started.",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Start with the user need.", response.text)
        self.assertIn("Then agree on a small first step.", response.text)

        messages = self.client.get(
            f"/api/conversations/{conversation_id}/messages"
        ).json()
        self.assertEqual([message["role"] for message in messages], ["user", "assistant"])
        self.assertEqual(
            messages[-1]["content"],
            "Start with the user need. Then agree on a small first step.",
        )

    def test_atlas_document_proposal_is_pending_until_approved(self):
        conversation_id = self.create_conversation("bridge")
        response = self.chat_with_atlas_proposal(
            conversation_id,
            {"title": "Product brief", "content": "Confirmed: launch with a web experience."},
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('"type": "document_draft"', response.text)
        self.assertEqual(self.client.get("/api/project-documents").json(), [])
        messages = self.client.get(
            f"/api/conversations/{conversation_id}/messages"
        ).json()
        draft = messages[-1]["document_draft"]
        self.assertEqual(draft["status"], "pending")
        self.assertEqual(draft["title"], "Product brief")

        approved = self.client.post(
            f"/api/project-document-drafts/{draft['id']}/approve"
        )
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "saved")
        documents = self.client.get("/api/project-documents").json()
        self.assertEqual(len(documents), 1)
        self.assertEqual(documents[0]["title"], "Product brief")
        self.assertEqual(
            documents[0]["content"], "Confirmed: launch with a web experience."
        )

        repeated_approval = self.client.post(
            f"/api/project-document-drafts/{draft['id']}/approve"
        )
        self.assertEqual(repeated_approval.status_code, 200)
        self.assertEqual(len(self.client.get("/api/project-documents").json()), 1)

    def test_dismissed_atlas_draft_does_not_change_project_documents(self):
        conversation_id = self.create_conversation("bridge")
        response = self.chat_with_atlas_proposal(
            conversation_id,
            {"title": "Sprint plan", "content": "Proposed: validate the core workflow."},
        )
        draft = self.client.get(
            f"/api/conversations/{conversation_id}/messages"
        ).json()[-1]["document_draft"]

        dismissed = self.client.post(
            f"/api/project-document-drafts/{draft['id']}/dismiss"
        )
        self.assertEqual(dismissed.status_code, 200)
        self.assertEqual(dismissed.json()["status"], "dismissed")
        self.assertEqual(self.client.get("/api/project-documents").json(), [])
        self.assertEqual(
            self.client.get(f"/api/conversations/{conversation_id}/messages").json()[-1][
                "document_draft"
            ]["status"],
            "dismissed",
        )

    def test_atlas_cannot_overwrite_changed_or_imported_documents(self):
        created = self.client.post(
            "/api/project-documents",
            json={"title": "Product brief", "content": "Original requirements."},
        )
        library_document_id = created.json()["id"]
        original_document = next(
            document
            for document in self.client.get("/api/project-documents").json()
            if document["id"] == library_document_id
        )
        update_conversation_id = self.create_conversation("bridge")
        self.chat_with_atlas_proposal(
            update_conversation_id,
            {
                "title": "Updated brief",
                "content": "Atlas proposal based on the old version.",
                "document_id": library_document_id,
                "expected_updated_at": original_document["updated_at"],
            },
        )
        update_draft = self.client.get(
            f"/api/conversations/{update_conversation_id}/messages"
        ).json()[-1]["document_draft"]
        self.client.put(
            f"/api/project-documents/{library_document_id}",
            json={"title": "Current brief", "content": "Reddy's newer edits."},
        )

        stale_approval = self.client.post(
            f"/api/project-document-drafts/{update_draft['id']}/approve"
        )
        self.assertEqual(stale_approval.status_code, 409)
        current_document = self.client.get("/api/project-documents").json()[0]
        self.assertEqual(current_document["content"], "Reddy's newer edits.")

        imported = self.client.post(
            "/api/project-documents/import",
            json={
                "documents": [
                    {
                        "title": "Imported requirements",
                        "source_path": "planning/requirements.md",
                        "content": "Imported source of truth.",
                    }
                ]
            },
        )
        self.assertEqual(imported.status_code, 200)
        folder_document = next(
            document
            for document in self.client.get("/api/project-documents").json()
            if document["source"] == "folder"
        )
        imported_conversation_id = self.create_conversation("bridge")
        self.chat_with_atlas_proposal(
            imported_conversation_id,
            {
                "title": "Modified imported requirements",
                "content": "Attempted modification.",
                "document_id": folder_document["id"],
            },
        )
        imported_history = self.client.get(
            f"/api/conversations/{imported_conversation_id}/messages"
        ).json()
        self.assertNotIn("document_draft", imported_history[-1])
        folder_after = next(
            document
            for document in self.client.get("/api/project-documents").json()
            if document["source"] == "folder"
        )
        self.assertEqual(folder_after["content"], "Imported source of truth.")

    def create_conversation(self, agent_id: str) -> str:
        response = self.client.post(
            "/api/conversations", json={"agent_id": agent_id}
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["id"]

    def chat_with_atlas_proposal(
        self, conversation_id: str, proposal: dict[str, str]
    ):
        class ProposalModels:
            def __init__(self):
                self.request_count = 0

            def generate_content_stream(self, **kwargs):
                self.request_count += 1
                if self.request_count == 1:
                    function_call = main.types.FunctionCall(
                        name="propose_project_document",
                        args=proposal,
                    )
                    function_part = main.types.Part(
                        function_call=function_call,
                        thought_signature=b"test-thought-signature",
                    )
                    return [
                        SimpleNamespace(
                            text=None,
                            function_calls=[function_call],
                            candidates=[
                                SimpleNamespace(
                                    content=SimpleNamespace(parts=[function_part])
                                )
                            ],
                        )
                    ]
                return [SimpleNamespace(text="Review this proposed document.")]

        class ProposalClient:
            def __init__(self, **kwargs):
                self.models = ProposalModels()

        with (
            patch.object(main.genai, "Client", ProposalClient),
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
        ):
            return self.client.post(
                "/api/chat",
                json={
                    "conversation_id": conversation_id,
                    "agent_id": "bridge",
                    "message": "Explore options and propose a useful artifact.",
                },
            )


if __name__ == "__main__":
    unittest.main()
