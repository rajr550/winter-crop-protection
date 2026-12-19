# FarmSaathi · Local farmer PWA

The current app is in [app](app). It uses browser JavaScript, CSS, a web app manifest and a service worker, plus the existing Three.js farm. The design folder also contains the earlier standalone prototypes. The React roadmap below is historical.

## Run on this Windows laptop

Start from the repository root with the existing Python environments installed. Use the root environment for the agent and advisor and the separate Central environment for Phase 3. On a fresh checkout, follow the [root setup](../README.md) and [Central setup](../central%20system/README.md) first.

In PowerShell, build the farm once per checkout or after edits to the 3D scene.

~~~powershell
npm.cmd ci --prefix frontend/design
npm.cmd run build --prefix frontend/design
~~~

In one terminal run Central and wait for PASS.

~~~powershell
Set-Location 'central system'
.\.venv\Scripts\python.exe -m services.central.phase3 --serve
~~~

In another terminal at the repository root run the PWA.

~~~powershell
.\.venv\Scripts\python.exe -X utf8 frontend/local.py
~~~

Open [FarmSaathi](http://127.0.0.1:4173/) in a regular Chrome window. Use the install control in the address bar or the browser menu. Keep both terminals running while using the app. Ctrl+C stops each service. This loopback build is for the laptop. Installing on a phone will require an accessible HTTPS deployment.

- Home, My plan and My farm read Central's simulated Jaipur farm via a read-only adapter. The server uses local demo account A. The dashboard refreshes every minute. Restart Central when the temporary login expires.
- Ask starts a disposable Member 2 conversation with Member 3 over local HTTPS, copying the resource snapshot and temperature from Central. It uses its own simulated clock, catalogue and plan. There is no shared chat history, write-back, free-form LLM, cloud delivery or real farm advice.
- Only the app shell and artwork are cached. When disconnected the app displays a server warning. Reconnect or refresh to read farm data again. Keep both services on loopback.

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
