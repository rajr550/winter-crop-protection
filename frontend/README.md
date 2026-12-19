# FarmSaathi · Integrated local PWA

This branch connects the farmer app to the [Phase 4 local simulation](../PHASE4.md). Use the app with fictional data only. No AWS account, real farmer information or field decisions are needed.

## Start on Windows

Run these commands from the repository root for a fresh checkout. Use Windows x64, Node.js, uv and Python 3.12.

~~~powershell
uv venv .venv-pwa --python 3.12
uv pip install --python .venv-pwa/Scripts/python.exe -r requirements-phase2.txt
npm.cmd ci --prefix frontend/design
npm.cmd run build --prefix frontend/design
.\prepare-phase2.ps1
~~~

The last setup step downloads and verifies about 1.2 GB of local model files. Run the command below for each new session. The preview port lets an older 4173 session stay open.

~~~powershell
.\.venv-pwa\Scripts\python.exe -X utf8 frontend/local.py --preview --models
~~~

Wait until the URL prints. Open [FarmSaathi](http://127.0.0.1:4174/) in Chrome. Use the install control in the address bar. Keep the terminal running. Ctrl+C stops the pilot. A restart creates a fresh disposable database and resets the farmer's actions.

## Try the shared workflow

1. Open the bell and mark the test warning read. View the initial pump task in My plan. The fixture starts at plan v3 and resource version 5.
2. Choose Report a problem on Home, then Pump stopped. Cancel once, then try again and confirm. Check that My farm shows the pump unavailable and still shows 8,000 L. The manual inspection should appear in plan v4.
3. In My farm select Update resources and enter a new water total. Review the proposed change in Ask. Cancel to leave the balance untouched.
4. Open a pending task. Inspect the requirements before marking it done. Completing a task debits the applicable simulated resources. If a task is infeasible, report it and request a new plan.
5. Reload to check the conversation, pending approval, inbox and plan. The language switch changes controls and future responses. The main screens show short localized summaries. Ask → Original replies preserves the last ten original messages, including replies in earlier languages.

## Scope

- The app uses plain JavaScript, a manifest, service worker and a Three.js miniature. It caches static files only. If disconnected, refresh after reconnecting. A laptop loopback address cannot serve another device.
- The local Python adapter runs one simulated farmer and a fixed Jaipur scenario. It serializes browser requests, relays messages through the pilot's internal WebSocket clients and emulated FIFO, and fetches Central's current state. It uses the shared PostgreSQL store, local worker and advisor. No browser credentials or private server keys are needed. The adapter returns up to 80 conversation entries.
- Exact commands use the command parser. For other messages the adapter runs verified Qwen2.5 1.5B locally to classify the request. Rules extract explicit quantities and require approval before resource writes. Try “How cold is it on my farm right now?” or “paani bas 1000 ltr he aur pump me dikkat he”. The PWA summarizes structured results. This supports a limited range of farm questions and can misunderstand ambiguous messages.
- With `--models`, the Phase 4 advisor also uses MiniLM and Qwen on simulated evidence. The test harness limits evidence selection to 32 generations per session. Restarting resets the exercise. Without that flag the advisor uses the test selector. Chat uses the verified local model when installed, with a command fallback.
- External notifications, operational agronomic evidence, live forecasts, multi-user sign-in and deployment require separate work. The simulated clock does not advance with the laptop clock.

## Browser check

With the pilot running and Chrome installed, make Playwright Core available to Node and run `node frontend/check.cjs --preview`. This checks installation eligibility, the inbox, layout at five widths in three languages, the offline shell and reconnection.

## Device checks and release

The bell offers an optional simulated browser notification. Only enable it on a device where you want a test. The open app can check the local inbox. Stop test alerts in the same menu. A browser permission grant alone cannot deliver alerts after the app closes.

For a real deployment, serve the built static files over HTTPS, replace this single-account demonstration server with authenticated Central endpoints and connect the browser to the ticketed WebSocket. Implement browser PushManager opt-in, register the subscription with Central, store VAPID private keys on the server and implement push and unsubscribe handling in the service worker. Verify receipt on a real phone with the app closed. Central must use reviewed agricultural evidence and validated weather monitoring before operational use. Confirm the deployment destination and budget before provisioning AWS resources.

## Earlier frontend plan

**Working name · Design stage · Branch `codex/farmer-frontend` · Based on `f7f54b9`**

A farmer opening the app in the evening should be able to answer three questions in ten seconds. Is my field at risk? When? What should I do first?

![The farm at dusk with a frost warning, three interactive field labels and illustrated bottom navigation](design/farm-desktop.png)

**Current concept** — Open `FarmSaathi.html` in a browser. This single file includes the interactive 3D farm and runs offline. Drag the farm or use the arrow keys, tap Tomato or Wheat to open a task, or tap Water to check resources. The main plan button works without rotating the farm. Jaipur, the warning, crops, tasks and resource values are fictional. Only the language preference can persist between visits.

**From a fresh checkout** — In `frontend/design`, run `npm ci` then `npm run build` to generate `../FarmSaathi.html`. The [source page](design/farm-view.html) also works directly with a still farm before the build. The [original flat preview](design/preview.html) remains available for comparison.

**Try it** — Switch to मराठी or हिंदी at the top right. Open the plan, tap a task, then report a broken pump in Ask. Cancel once, then confirm. Check My farm to see that the pump changed and the water quantity stayed at 8,000 L. Reset restores the sample. Ask uses preset choices in this preview. Free typing, sign-in, live data and device notifications are planned.

## 1. First visit and everyday use

Start with three large language choices in their own scripts, then sign-in. Existing users go straight to their selected farm. For a new farm, ask for the location and crop details needed by Central in short steps. Offer manual location entry alongside optional device location. Confirm the village and farm before showing a forecast. Never fall back to the sample location.

Keep the language button visible at the **top right**, beside the alert bell. Show a globe and the current language name. Switching takes effect immediately, keeps the open screen, scroll position and unsent draft, and updates the saved preference when signed in. Leave original messages intact. Request future replies in the selected language. Have native speakers check the agricultural terms before the pilot.

Use **four illustrated, labelled tabs** in a floating dock at the bottom on both phones and larger screens. The bell opens an inbox from any tab.

| Screen | First thing the farmer sees | Main interaction |
| --- | --- | --- |
| Home | Farm and village, current risk, local time window and one large action | Open the latest plan or tap the field labels for tasks and resources. Add the last update when Central provides live data. |
| My plan | Tasks in deadline order, each with a crop, plot, action, time and status | Open one task for steps and requirements. Choose “Done” or “I can’t do this”. |
| Ask | Current alert conversation with simple example phrases | Type naturally or tap a common problem. Review proposed changes before confirming. |
| My farm | Selected farm, plots, crops, water, equipment and workers | Switch farms or edit a resource. Show old and new values with units before saving. |

If there is no open conversation, explain when Ask becomes available and link to My farm. Keep previously closed conversations read-only. Keep settings and sign-out under My farm.

## 2. Visual direction

Let the farm fill the screen. Put the location directly in the sky and keep the frost warning legible beside the scene on desktop and above it on phones. Three.js draws a small farm with a turning windmill, crop rows, tractor and pond. The layout keeps the same labelled controls on a still image when WebGL is unavailable. Production should also offer a low-data option that skips loading the 3D engine.

- Use a lavender-to-apricot sky, plum text `#28213E`, warm ivory surfaces `#FFFBEF` and yellow highlights `#FFDB61`. Pair status colours with words and an icon. The sunset is decorative and does not represent live weather.
- Use 17–18 px body text, generous Devanagari line spacing, system fonts with a local Noto Sans Devanagari fallback, and at least 48 × 48 px tap targets. Allow wrapping at 200% zoom.
- Use short button feedback and gentle transitions. Respect reduced motion, support keyboard and screen readers, and keep the text composer above the mobile keyboard. Avoid autoplay, carousels and charts on Home.

## 3. Decide what the farmer should see

| Situation | Home behaviour |
| --- | --- |
| Fresh assessment, no active warning | Show the latest check time and a quiet “View weather” action. |
| Active risk, verified plan | Show severity, affected plots, dates and times in the farm’s time zone, then “View my plan”. Include a date when the window crosses midnight. |
| Active risk, plan unavailable | Keep the warning visible. Say “No confirmed plan yet”, offer refresh and open Ask when available. Never invent tasks. |
| Missing, stale or offline data | Show “Current risk unavailable” with the last known warning and its timestamp clearly marked. Keep the cached view read-only. |
| Revised or closed incident | Fetch the current state, highlight changed tasks or show the closure notice. Hide obsolete actions and reminders. |

**Example conversation** — A farmer writes “paani bas 1000 ltr he aur pump me dikkat he”. Show the farmer’s text immediately with a sending status. If the agent needs clarification about the pump, show its question. Display only the exact changes Central proposes. If the confirmation covers water alone, leave the pump untouched. Wait for Central to confirm the save and fetch the latest plan before showing new tasks.

## 4. Implementation and team boundary

Build an installable **React + TypeScript + Vite** web app in this folder. Use CSS variables and responsive layouts, Lucide icons with text labels, i18next for English, Hindi and Marathi, TanStack Query for server data, and a service worker for the app shell. Keep farm-specific cached data separate per account and clear it on sign-out. Keep credentials, message history and private APIs out of the service worker cache.

Member 1 owns backend integration. The frontend talks only to Central. Start with a local sample adapter and a separate live adapter behind the same typed interface. Live failures must never activate sample data. Keep AWS credentials, model calls, queues, risk calculations and plan generation on the server.

Use [Central’s API contract](../central%20system/contracts/openapi.json) and [integration notes](../central%20system/INTEGRATION.md) as the starting point. All REST paths below use `/api/v1`.

| Feature | Connection to Central |
| --- | --- |
| Profile and farms | Read `/farmers/me` and `/farms`. Preserve other profile fields when saving the language with PUT. |
| Home | Read `/dashboard?farm_id=…` for the summary. Get details from `/farms/{farm_id}/risk`, `/weather` and `/resources` under that farm. |
| Plan | Fetch `/incidents/{incident_id}/plan`. PATCH `/tasks/{task_id}` with the plan version and `COMPLETED` or `INFEASIBLE`. Preview undo is local only. |
| Ask | POST `/ws-ticket` and connect to `/ws/v1?ticket=…` within 30 seconds. Send `USER_MESSAGE` with message, conversation and incident IDs, language, content and attachments. |
| Approval | Send one explicit `CONFIRMATION_RESPONSE` with the confirmation ID and decision. Never treat typed “yes” as approval or issue a second resource write. Direct edits in My farm use a versioned resource PATCH. |
| Alerts | Read `/notifications`. Acknowledge explicitly via `/notifications/{notification_id}/ack`. Offer `/push/subscriptions` after explaining alerts. Keep the inbox usable if permissions are declined. |

Reuse the same UUID idempotency key for an identical REST write retry. On a conflict, reload and show what changed. On reconnect, refresh the dashboard, recover paginated `/conversations/{conversation_id}/messages?after_seq=…` and remove duplicates by message ID and sequence. Refresh the plan on `PLAN_UPDATED`. Check the current incident before opening an old notification.

## 5. Build and merge in stages

1. **Review the preview.** Ask farmers to identify the warning, change language, find their first task and cancel an edit without coaching. Record confusing words and taps.
2. **Build independently.** Implement the four screens, onboarding, translations and sample states. Test small phones, low bandwidth, offline recovery, long translations and keyboard navigation.
3. **Connect reads first.** With Member 1, agree on the integration branch and commit, sign-in flow, test URL, allowed browser origin, farm time zone and sample accounts. Compare the updated contract with this baseline. Connect Home and My plan first.
4. **Connect actions.** Add free-form chat, approvals, tasks, inbox and optional push. Verify a pump update changes only the pump, survives reconnect and appears once on two devices. Check declined, expired and repeated approvals. Verify actual phone delivery separately from inbox acknowledgement.
5. **Review before merging.** Run component tests and Playwright flows in all three languages. Test at 320–1280 px and on an Android phone outdoors. Aim for four of five pilot users to find the next task within ten seconds unaided. Review advice wording with Member 3. Share a draft pull request only once the team agrees on the target branch. Keep all frontend changes off `main` until review.
