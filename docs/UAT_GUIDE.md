# UAT guide: running Madhyast Satellite Intelligence on your computer

## 1. Start

Open Terminal and run:

```bash
cd ~/Documents/GitHub/Areacnut_Mockup_Screens/satellite-platform
scripts/run-local.sh
```

The first run takes a few minutes: it installs dependencies and loads the UAT data. After that, it starts
in seconds.

| Open | Address |
|---|---|
| Web console | http://localhost:8080 |
| Field app (LRP) | http://localhost:8080/field |
| API reference | http://localhost:8080/docs |

To stop: press **Ctrl+C** in that Terminal, then run `scripts/stop-local.sh`. Your data is kept.
To start again from the clean UAT snapshot, run `scripts/run-local.sh --reset`.

**Requirements**

- Postgres.app installed (it is already on this Mac).
- Python 3.12.
- Internet access, for map tiles, new satellite images and weather.

## 2. What data is loaded

| Data | Source |
|---|---|
| 1,246 farmers and farms | Your survey extract (`satellite-v2/farmers.json`) |
| 95 monitored farms | 10 walked boundaries that pass FR-GIS-04, plus 85 trusted GPS pins |
| 325 satellite scenes, 3,051 farm observations | Real Sentinel-2 / Sentinel-1 images, June 2025 – 26 Nov 2026 |
| Own-normal baselines | 2,124, for all 95 monitored farms (from the 2025 season) |
| Daily weather | NASA POWER, Aug – Nov 2026 |
| Rule sets | v2026.2 (retired), v2026.3 (retired), v2026.4 (live) for programme `areca-shivamogga` |
| Alerts | Produced by replaying the rules weekly over the real images |

While the app is running, the worker and scheduler keep going in the background. New images are searched
every 6 hours, weather is fetched daily, and the rules run daily.

## 3. Test users

On the sign-in screen, pick a user. No password is needed for local UAT; production uses your identity
provider.

| User | Role | Use it to test |
|---|---|---|
| Admin | Everything | Configuration, users, schedules, audit |
| Agronomy Lead (board) | Agronomist | Review and approve board items (FR-AI-01), dispatch to LRPs, close |
| Malnad HFPCL Manager | FPO manager | Sees escalated overdue field work for Sagar and Thirthahalli |
| Rule Author | Writes rules | Create a draft, edit rules, simulate, submit |
| Agronomy Lead, Data Science Lead | Approvers | Approve or reject, and activate (two different people are needed) |
| Analyst | Analysis | Alerts, simulation, pipeline runs |
| Data Manager | Farm data | Import and edit farms |
| LRP Sagar 01 / Thirthahalli 01 / Shivamogga 01 | Field officers | Field app, their assigned alerts, field checks |

To switch user, use **Sign out** (bottom-left in the console, top-right in the field app).

## 4. UAT scenarios

The console navigation follows the Satellite Intelligence design. See
[V2_ALIGNMENT.md](V2_ALIGNMENT.md) for what each screen shows.

### A. Today and Command centre (Admin or Agronomy Lead)

1. **Today**:
   - Check the attention cards (awaiting approval, overdue, boundary walks, data fixes).
   - Check farm status counts and crop health by taluk.
   - Switch the map between crop health, risk score and mapping level.
2. **Command centre**:
   - Check farms observed on the last pass, image-to-action latency and data freshness.
   - Check health by society and the latest signals.

### B. Coverage & enrolment (Admin or Agronomy Lead)

1. Follow the funnel from 1,246 surveyed farmers to 95 monitored.
2. **Data readiness queue**: click **Send to data steward** on a check (e.g. "Boundary with 3–5 points"). Data-fix
   items appear on the workflow board, assigned to the LRP covering each farm.
3. **Villages by mapping gap**: click **Request walk** on a village in Sagar taluk. A boundary-walk task goes to
   LRP Sagar 01.

### C. Exception dashboard

1. Filter by taluk, society or issue.
2. Read the risk map, village clusters, supply at risk and the ranked table.
3. Click a row to open its plot, or **Send** to create a review item.
4. Read the crop verification table (pins with no crop canopy).

### D. Plot intelligence

Open a farm with a walked boundary, e.g. NCCF/KA/1061, from Farmers & plots or with search.

1. Read the five farmer labels.
2. Intra-plot map:
   - Switch **Zone status / Index value / Change since last image**.
   - Pick indices and image dates.
   - Toggle **Management zones**.
3. Read the plot statistics (z peers), the zones table and detected patterns.
4. Season trend: check the similar-farms band, hollow (partial) points and radar-estimate diamonds. Rainfall is
   listed underneath.

### E. Workflow board: full cycle

1. As **Admin**, run the rules (**Imagery pipeline → Run rules now**), or use items already on the board.
2. As **Agronomy Lead (board)**:
   - Open a card in **New** → **Start review** → **Approve** (approval needs this role).
   - Then **Send to LRP**: it is dispatched automatically to the LRP whose territory covers the farm.
3. As **LRP Sagar 01**, in the field app (`/field`):
   - **My field tasks** → open the task → **Record field check**.
   - Choose an outcome, add notes, capture location and add a photo → **Save**.
4. Back on the board, the card is in **Verified**:
   - It shows the geo-fence distance, the photo and **PoP credit** (given only when the location was captured
     within 100 m of the farm).
   - As Agronomy Lead, **Close** it.
5. Escalation: items past their due date escalate hourly. Level 1 is the FPO manager; level 2, two days later, is
   the agronomy lead.

### F. Field & farmer app preview

Open **Field & farmer app** and switch **ಕನ್ನಡ / English**. The four cards (task card, WhatsApp farmer card,
stale "scout first" card and boundary-walk card) use live board items.

### G. Change a rule with two-person approval (Rule Author → two Approvers)

1. As **Rule Author**: **Rule engine** → **New draft rule set** (label e.g. `v2026.5`, from the live set).
2. Edit a rule's JSON and **Save rule**. Invalid values are rejected with a reason.
3. **Simulate** on past images, and **Try a rule on a farm**.
4. **Submit for review**.
5. **Agronomy Lead** (rule approver) approves, then **Data Science Lead** approves and **Activates**.
6. **Rule calibration** shows the active set and per-rule accuracy as field checks arrive.

### H. Register a farmer and walk the perimeter (LRP, field app)

1. **Register new farmer** → 7 steps → **Walk the perimeter** (on a computer use **Tap on map**) → **Submit**.
2. The result shows the FR-GIS-04 check and whether the farm is monitored.
3. Within minutes its satellite history (including 10 m grids) is backfilled from images already processed.
4. **Find a farmer** → re-walk an existing farm. A bad walk never erases a good boundary.

### I. Walking with a real phone (GPS)

**Android app (recommended):** run `scripts/run-local.sh --lan`, install
`mobile/dist/Madhyast-Field-1.0.0-debug.apk` and enter the printed server address. See
[USER_MANUAL.md](USER_MANUAL.md) section 8.

**Phone browser:**

1. Run `scripts/run-local.sh --https`.
2. Open the printed `https://<your-ip>:8080/field` on a phone on the same Wi-Fi and accept the certificate once.
3. **Walk with GPS** → **Start walking** → **Finish**.

### J. Pipeline, configuration and requirements

- **Imagery pipeline**:
  - Check cloud cover per pass and click a scene for its processing steps.
  - Check plot quality and AOI masks.
  - **Search new images** queues a real Sentinel search.
- **Regions & crops**: regions, crop library and crop calendars; create a programme for another crop or region.
- **Requirements**: all 32 requirements with their implementation status. Each one links to its screen.

## 5. Recording UAT findings

For each issue, note:
- the screen (the address bar shows it, e.g. `#/alert/13`),
- the user you were signed in as,
- what you expected versus what happened.

Server logs are in `.localdb/worker.log`. Every API response carries an `X-Request-Id` header; quote it for
API errors.

## 6. Known limits in this UAT build

- The Android app records GPS with the screen on (kept awake while walking). Background GPS with the screen off
  is a separate step. An iPhone build needs full Xcode.
- Map imagery comes from Esri World Imagery (licensed for evaluation). Production needs a licensed basemap
  or Sentinel-2 cloudless tiles.
- Precision and recall stay empty until LRPs record field checks.
