# FarmSaathi team handoff

Both collaborators have write access in the private repo. Start here on Windows x64. Each person runs an independent sample farm on their own laptop. The browser and backend run together, including disposable PostgreSQL, Central, the conversation worker, the advisor interface and simulated AWS delivery. No Docker, AWS login or account owner is needed for this mode.

## First run

Install Git, Node.js LTS with npm, and uv. If missing, install from PowerShell and reopen the terminal.

~~~powershell
winget install --id Git.Git -e
winget install --id OpenJS.NodeJS.LTS -e
winget install --id astral-sh.uv -e
~~~

Use your own GitHub login. Clone into a short local path outside synchronized folders. Use a fresh directory to preserve any existing work.

~~~powershell
git clone --branch codex/team-handoff https://github.com/rajr550/winter-crop-protection.git FarmSaathi
cd FarmSaathi
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-FarmSaathi.ps1
~~~

The launcher uses uv to obtain Python 3.12 if needed, installs pinned packages and builds the 3D frontend. First setup needs internet. ExecutionPolicy applies only to this process. Review the script before running. Wait for the printed URL and open http://127.0.0.1:4174 in Chrome. Leave the terminal open. Repeat just the last command on future runs. Ctrl+C stops the session. Restart resets the sample data.

## Verify the handoff

With the app stopped, run the following from the repository root.

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-FarmSaathi.ps1 -Smoke
~~~

Look for PASS. This loads each PWA file and the dashboard, submits a Hinglish pump and water change, verifies no early write, confirms it, and checks for 1,000 L, unavailable pump and a new plan version. The test closes itself. For manual testing try "How much water do I have left?" and "and workers?" in Ask. Report a problem, cancel once, then confirm.

## Optional local models and evidence

~~~powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Start-FarmSaathi.ps1 -Models
~~~

Allow about 1.2 GB for first-time verified downloads. This enables Qwen and the local encoder. Without the downloads the quick start uses commands, patterns and scripted advisor responses. If models were previously installed the chat router can also use the verified local Qwen files in preview mode.

Member 3 added 20 review records for five crops in commit 543423a. See [FROST.md](agentic-intelligence/intelligence/knowledge_base/FROST.md) for the separate review environment and pgvector setup. Keep review candidates out of operational farm plans until reviewed. The default integrated PWA uses a synthetic Jaipur incident. The new serverless pilot is a separate, partial backend that displays links to the source documents.

## Ownership and current decisions

- Atharva can continue Central in `central system/services/central`. The Open-Meteo connector was tested. The persistent monitor needs a dedicated database and supervision. Real weather is intentionally classified UNKNOWN without reviewed rules. Finish identity, isolation, real incident triggering and device delivery.
- Shiv can continue `agentic-intelligence/intelligence` and the reviewed evidence workflow. Agree on validated crop, location and growth stage rules with Central.
- Both inherit Member 2's `agent`, `frontend`, `infra` and tests. Pick one deployment operator per change. First cloud milestone is an authenticated private backend. Keep the integrated local version as the reference for approval, ledger and replan behavior. Port those behaviors before replacing it.
- [Existing AWS resources, policies, errors and next commands](infra/TEAM-AWS.md). Keep everything team-only. No public website, anonymous URLs, plan upgrades or shared keys.
- Branch from this handoff for each change. Use PRs into main after review. The repo owner retains administration and billing responsibility until separately transferred.

If a port is busy close the previous FarmSaathi process. If package installation failed, rerun the launcher. For a failed model digest, stop and verify the download before retrying. Avoid copying another laptop's virtual environment, temporary database, browser state or AWS configuration. Never commit local logs.
