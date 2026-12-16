# Vajra AI — Product Intelligence Workspace

A local agent conversation workspace built with Angular and FastAPI. Vajra AI is high-voltage AI product engineering: Atlas navigates requirements and sprint plans, Aura crafts interfaces and visual systems, Bolt architects and builds production code, and Trace verifies execution paths and edge cases. Each role has its own guidance and saved conversations. The backend streams Gemini responses and stores conversations and project documents in a local SQLite database.

## Deploy

The Angular frontend is published to GitHub Pages by `.github/workflows/deploy-pages.yml` after changes reach `main`. GitHub Pages only hosts static files; the FastAPI backend must run separately in a Docker-capable service with an HTTPS URL and persistent storage. Do not deploy the backend with an ephemeral filesystem: SQLite contains conversations and documents and must survive restarts. SQLite deployment is intended for one backend instance.

The Pages workflow expects the repository Actions variable `VAJRA_API_BASE_URL`, set to the backend's HTTPS origin (for example, `https://api.example.com`, with no path). In the repository settings, enable Pages with **GitHub Actions** as the source. The build inserts this public URL into the frontend; it is not a credential.

Before making the backend reachable:

1. Register a **GitHub OAuth App**. Set its callback URL to `https://<backend-host>/auth/callback`; its homepage can be `https://balashekarreddy9-cmyk.github.io/vajra-ai/`.
2. Set these values in the backend host's environment/secret settings, not in source files or frontend settings:
   - `APP_ENV=production`
   - `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`
   - `GITHUB_ALLOWED_USER_ID` set to the numeric ID of the one GitHub account allowed to sign in
   - `VAJRA_SESSION_SECRET` set to a random secret of at least 32 bytes (generate locally with `py -c "import secrets; print(secrets.token_urlsafe(48))"`)
   - `VAJRA_FRONTEND_ORIGIN=https://balashekarreddy9-cmyk.github.io`
   - `VAJRA_FRONTEND_URL=https://balashekarreddy9-cmyk.github.io/vajra-ai`
   - `GITHUB_CALLBACK_URL=https://<backend-host>/auth/callback`
   - `GEMINI_API_KEY` set to your existing key
   - `OPENCODE_ZEN_API_KEY` set to your OpenCode Zen key (optional fallback when Gemini is busy), with `OPENCODE_ZEN_MODEL` set to a model enabled on your OpenCode Zen account
   - `VAJRA_DATABASE_PATH=/var/lib/vajra/agent_workbench.sqlite3`, with that directory mounted on the host's persistent disk
   - `VAJRA_GITHUB_APP_ID`, `VAJRA_GITHUB_INSTALLATION_ID`, and `VAJRA_GITHUB_PRIVATE_KEY` for the GitHub App installed only on `balashekarreddy9-cmyk/arth-iq`
   - `VAJRA_GITHUB_REPOSITORY=balashekarreddy9-cmyk/arth-iq`
3. Use a host that provides HTTPS and a persistent mounted volume. Review its free-tier limits and any storage/runtime charges before enabling it; the repository does not provision a paid service.
4. Set the Pages API URL variable, merge the workflow to `main`, and verify sign-in, API calls, and data persistence after a backend restart.

Production API routes require a short-lived session issued only after GitHub OAuth confirms the allowlisted numeric user ID. The API has a per-account chat rate limit and returns no-store security headers. The browser keeps the session token in tab-scoped session storage; the OAuth callback returns it in the URL fragment, which is removed immediately by the frontend. The container disables Uvicorn access logs; disable query-string logging in any hosting proxy as OAuth callbacks contain a short-lived authorization code and state. Never share the session secret, OAuth client secret, or Gemini key.

Production disables local-filesystem access for Bolt. In production, Bolt accesses only `balashekarreddy9-cmyk/arth-iq` through the GitHub App installation. Grant the App **Contents: read/write** and **Pull requests: read/write**, and install it only on `arth-iq`; the backend additionally requests an installation token restricted to that repository and those permissions. Bolt commits changes to a new `vajra-ai/*` branch and opens a **draft pull request**; it never merges or pushes to the default branch. The App ID, installation ID, and PEM private key belong only in the backend host's environment/secret settings. Do not put them in the Vajra repo, frontend, or Pages Actions variables, and do not use a personal access token.

Files Bolt reads from `arth-iq` are sent to Google Gemini (or OpenCode Zen when the fallback is used) as model context. Never ask Bolt to read secrets or include credentials in a prompt. Environment and credential paths are excluded; common private-key and credential patterns are blocked on both reads and writes. CI, workflow, deployment, Docker, and infrastructure paths are excluded from listing, reads, and writes. These pattern-based checks are not a comprehensive secret scanner, so enable secret scanning and push protection on `arth-iq` where available.

For repository-side protection, protect `arth-iq`'s default branch with pull-request reviews and required checks, and configure GitHub Actions so workflow changes cannot run without human review. Keep the GitHub App installed only on `arth-iq` with the minimum required permissions. Vajra cannot enforce these GitHub repository settings through its restricted App token.

This repository includes [Copilot-specific security instructions](./.github/copilot-instructions.md) for assistants working in the Vajra workspace. They provide project guidance; they do not replace platform safety controls or human review.

## Requirements

- Node.js 22.12 or newer in the Node 22 line, or a supported newer LTS release
- Python 3.10 or newer
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey), and/or an OpenCode Zen API key for the DeepSeek fallback

## Configure Gemini

In PowerShell, from this project folder:

```powershell
Copy-Item server\.env.example server\.env
notepad server\.env
```

Set `GEMINI_API_KEY` in `server\.env`. Keep this file private; it is ignored by Git and must never be added to frontend code. The default is `gemini-flash-lite-latest` for responsive, lightweight conversations. If your account uses a different available model, set `GEMINI_MODEL` to that model's name.

Optionally set `OPENCODE_ZEN_API_KEY` in `server\.env` to enable OpenCode Zen (DeepSeek) as an automatic fallback. When Gemini is busy or unavailable (503/429/network error) before any response text or tool call, the backend retries the same request on OpenCode Zen with the same agent instructions and tools, so Atlas document drafts and Bolt workspace tools keep working. If Gemini has already streamed text or run a tool, no fallback occurs. Set `OPENCODE_ZEN_MODEL` to a model enabled on your OpenCode Zen account (default `deepseek-v4.1-flash`); verify availability in the OpenCode Zen console, since model catalogs change. At least one of `GEMINI_API_KEY` or `OPENCODE_ZEN_API_KEY` must be set.

To let Bolt edit a local repository, set `VAJRA_WORKSPACE_ROOT` to its absolute folder path in `server\.env`, for example:

```text
VAJRA_WORKSPACE_ROOT=C:\Users\balas\Documents\projects\arth-iq
```

Restart the FastAPI backend after changing this setting. The backend runs on this PC and confines Bolt's list/read/write tools to that one configured folder. It excludes Git internals, dependency/build folders, environment and credential files, and symlinks. Files Bolt reads are sent to Gemini as model context, so do not store secrets in ordinary source files. Bolt cannot run commands, install packages, commit, or push; review the working-tree diff and run checks yourself. Do not expose the FastAPI port beyond loopback.

## Run locally

Open two PowerShell terminals in the project folder.

Backend terminal:

```powershell
cd server
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Frontend terminal:

```powershell
npm install
npm start
```

Open [http://localhost:4200](http://localhost:4200). Angular proxies `/api` requests to the local FastAPI server. The backend binds to loopback only; chat history is stored under `server\data`.

Without a configured API key, the workspace still opens and reports the setup issue in the UI, but chat requests are rejected with a clear message. In production, the backend requires GitHub sign-in before any private API operation. The local repository connection described above is for local development only and is disabled in production.

## Conversation history

Select **History** in the top bar to browse up to the 100 most recent saved conversations and reopen one with its original agent. The backend automatically deletes older conversations (including their messages and drafts) at startup and when a new conversation is created. **New conversation** clears the current chat view but does not immediately delete saved messages. History is stored in the SQLite database configured by `VAJRA_DATABASE_PATH` (locally, `server\data\agent_workbench.sqlite3`).

## Agents and project documents

- **Atlas** maps goals, requirements, decisions, and handoffs.
- **Aura** defines visual direction, interaction patterns, wireframes, and user flows before Bolt's engineering work.
- **Bolt** architects the solution and, when the GitHub App is configured in production, can inspect `arth-iq` and propose changes in a draft pull request.
- **Trace** checks edge cases, accessibility, and acceptance criteria.

Open **Org chart** in the sidebar for a compact view of the team and its roles.

Use **Project documents** to create shared project notes in Vajra AI or import a folder containing Markdown (`.md`, `.markdown`) and plain-text (`.txt`) files. Folder imports are local snapshots; select the folder again to sync later edits. Documents are stored in the SQLite database, not written back to the source folder.

All agents receive the shared project documents with each message. Atlas does not automatically read other agents' conversation histories, and chat messages are not used to generate summaries. Document contents and chat messages are sent to Google Gemini (or OpenCode Zen when the fallback is used) when you message an agent, so do not add secrets or information you do not want sent to those providers.

## Checks

```powershell
npm run build
```

For the API:

```powershell
cd server
python -m compileall main.py
python -m unittest
```
