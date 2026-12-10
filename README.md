# Vajra AI — Product Intelligence Workspace

A local agent conversation workspace built with Angular and FastAPI. Vajra AI is high-voltage AI product engineering: Atlas navigates requirements and sprint plans, Aura crafts interfaces and visual systems, Bolt architects and builds production code, and Trace verifies execution paths and edge cases. Each role has its own guidance and saved conversations. The backend streams Gemini responses and stores conversations and project documents in a local SQLite database.

## Requirements

- Node.js 22.12 or newer in the Node 22 line, or a supported newer LTS release
- Python 3.10 or newer
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)

## Configure Gemini

In PowerShell, from this project folder:

```powershell
Copy-Item server\.env.example server\.env
notepad server\.env
```

Set `GEMINI_API_KEY` in `server\.env`. Keep this file private; it is ignored by Git and must never be added to frontend code. The default is `gemini-flash-lite-latest` for responsive, lightweight conversations. If your account uses a different available model, set `GEMINI_MODEL` to that model's name.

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

Without a configured API key, the workspace still opens and reports the setup issue in the UI, but chat requests are rejected with a clear message. Without a configured repository, Bolt remains chat-only and the UI reports that no repository is connected.

## Conversation history

Select **History** in the top bar to browse up to the 100 most recent saved conversations and reopen one with its original agent. **New conversation** clears the current chat view but does not delete saved messages. History is stored locally in `server\data\agent_workbench.sqlite3`.

## Agents and project documents

- **Atlas** maps goals, requirements, decisions, and handoffs.
- **Aura** defines visual direction, interaction patterns, wireframes, and user flows before Bolt's engineering work.
- **Bolt** architects the solution and, when a local repository is connected, can inspect and write project files from the mission and Aura's design direction.
- **Trace** checks edge cases, accessibility, and acceptance criteria.

Open **Org chart** in the sidebar for a compact view of the team and its roles.

Use **Project documents** to create shared project notes in Vajra AI or import a folder containing Markdown (`.md`, `.markdown`) and plain-text (`.txt`) files. Folder imports are local snapshots; select the folder again to sync later edits. Documents are stored in the local SQLite database, not written back to the source folder.

All agents receive the shared project documents with each message. Atlas does not automatically read other agents' conversation histories, and chat messages are not used to generate summaries. Document contents and chat messages are sent to Google Gemini when you message an agent, so do not add secrets or information you do not want sent to Google.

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
