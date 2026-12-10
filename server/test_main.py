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

    def test_health_reports_missing_key(self):
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["configured"])

    def test_chat_returns_clear_error_without_key(self):
        conversation_id = self.create_conversation("bridge")
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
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
        (repository / "src" / "app.ts").write_text("export const app = true;\n", encoding="utf-8")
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
            traversal = main.execute_bolt_workspace_tool(
                "write_workspace_file",
                {"path": "../outside.txt", "content": "modified"},
            )

        self.assertEqual(listed["files"], ["src/app.ts"])
        self.assertEqual(read["content"].replace("\r\n", "\n"), "export const app = true;\n")
        self.assertEqual(written["action"], "created")
        self.assertEqual(
            (repository / "src" / "new.ts").read_text(encoding="utf-8"),
            "export const created = true;\n",
        )
        self.assertFalse(secret["ok"])
        self.assertFalse(traversal["ok"])
        self.assertEqual(outside_file.read_text(encoding="utf-8"), "outside repository")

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
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}),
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
