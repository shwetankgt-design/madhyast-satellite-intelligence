# Madhyast Satellite Intelligence: user manual

Version 1.0 · November 2026 · covers the web console, the field app (browser and Android), the rule engine,
the satellite data pipeline and day-to-day operations.

---

## 1. What the platform does

Madhyast watches every enrolled farm from space, decides with configurable rules when a farm needs attention,
and sends a field officer (LRP) to check it. What the LRP finds goes back into the system and is used to
measure how good each rule is.

```mermaid
flowchart LR
  A[Sentinel-2 optical<br/>Sentinel-1 radar<br/>NASA POWER weather] --> B[Pipeline<br/>search · cloud mask · per-farm indices · 10 m grids]
  B --> C[Rule engine<br/>live rule set per programme]
  C --> D[Workflow board<br/>review · approve · dispatch]
  D --> E[LRP field app<br/>task card · geo-fenced check · photo]
  E --> F[Rule calibration<br/>precision · recall]
  F -. change proposal .-> C
  G[LRP registers farmer<br/>walks the perimeter] --> B
```

| Term | Meaning |
|---|---|
| Farm tier | **Walked boundary** (polygon, best), **GPS pin** (a point, trusted if accuracy ≤ 30 m), **Not monitored** |
| Programme | A set of regions × crops with its own live rule set and approvers (e.g. `areca-shivamogga`) |
| Rule set | A versioned group of rules (e.g. `v2026.4`). Only one is live per programme |
| Alert / work item | A card on the workflow board: crop action, boundary walk or data fix |
| LRP | Local resource person (field officer). Role `field_officer` |
| Similar farms (peers) | Farms of the same crop, region and cohort, compared by z-score on the same image date |
| Own normal | The farm's own history for the same time of year (needs one past season of images) |

---

## 2. Getting started

### 2.1 Start and stop on your computer

```bash
cd ~/Documents/GitHub/Areacnut_Mockup_Screens/satellite-platform
scripts/run-local.sh
```

| Option | Use it when |
|---|---|
| *(none)* | Normal UAT on this computer only |
| `--lan` | Testing the **Android app** on a phone on the same Wi-Fi (plain http on your Wi-Fi address) |
| `--https` | Walking with GPS in the phone's **browser** (browsers need https for location) |
| `--reset` | Wipe the local database and reload the clean UAT snapshot |

| Open | Address |
|---|---|
| Web console | http://localhost:8080 |
| Field app (browser) | http://localhost:8080/field |
| API reference | http://localhost:8080/docs |

To stop, press **Ctrl+C** in that Terminal window, then run `scripts/stop-local.sh`. Your data is kept.

`--lan` and `--https` make the app reachable by anyone on the same Wi-Fi. Local sign-in needs no password,
so use them only on a trusted network.

### 2.2 Sign in

Local UAT shows a list of test users; pick one. Production uses your identity provider (OIDC), with the same
roles. To switch user, click **Sign out** (bottom-left in the console, top-right in the field app).

### 2.3 Roles

| Test user | Role | Can do |
|---|---|---|
| Admin | `admin` | Everything: configuration, users, schedules, pipeline, audit |
| Agronomy Lead (board) | `agronomist` | Review and **approve** board items (FR-AI-01), dispatch, assign, close |
| Malnad HFPCL Manager | `fpo_manager` | Sees escalated overdue work for Sagar and Thirthahalli |
| Rule Author | `rule_author` | Create draft rule sets, edit rules, simulate, submit for review |
| Agronomy Lead, Data Science Lead | `rule_approver` | Approve/reject drafts and activate. Two different people must approve |
| Analyst | `analyst` | Read alerts, run simulations, view pipeline runs |
| Data Manager | `data_manager` | Import and edit farm records |
| LRP Sagar 01 / Thirthahalli 01 / Shivamogga 01 | `field_officer` | Field app: register farmers, walk boundaries, do assigned field checks |
| — | `viewer` | Read-only |
| sat_user (team share link) | `partner` | Only **Plot intelligence** and **Production outlook**. No farm lists, search, board or other tabs; no Field app or home links |

Each user sees only their own tabs. A tab that is not theirs is hidden, typing its address takes them to their
first tab, and the server refuses its data (403).

| Role | Console tabs |
|---|---|
| Admin | All |
| Agronomy Lead | Today, Coverage, Farmers, Farm registry, Exceptions, Command centre, Plot, Production outlook, Imagery pipeline, Workflow board, Field and farmer app, Rule calibration, Requirements |
| FPO manager | Today, Farmers, Exceptions, Command centre, Plot, Production outlook, Workflow board |
| Analyst | Today, Farmers, Exceptions, Command centre, Plot, Production outlook, Imagery pipeline, Pull satellite data, Rule calibration, Rule engine |
| Rule author, Rule approver | Rule engine, Rule calibration |
| Data Manager | Coverage, Farmers, Farm registry |
| Field officer (LRP) | Workflow board (own tasks), plus the field app |
| Viewer | Today, Farmers, Exceptions, Command centre, Plot, Production outlook |

A user with several roles gets all of their tabs. The list is `ROLE_SCREENS` in `security.py`.

**Territory.** Field officers and FPO managers work only inside their territory (the areas set on their user,
e.g. `--areas Sagar`). They see, edit and are assigned only farms there. Asking for a farm outside it answers
"not found". Office roles (admin, agronomist, analyst, data manager, rule roles) see every farm.

Only Data Managers and Admins can bulk-import farms. Board work items are created by the office team.

---

## 3. The web console

The left menu follows five groups: **Today · Know the land · Monitor · Act · Govern**. Every screen has a
**How to read this screen** panel and FR tags that link to the requirement. The search box at the top finds
a farmer, village or work item. The address bar shows the screen (e.g. `#/plot/1061`); you can bookmark or
share it.

### 3.1 Today (`#/today`)

The start screen for managers.

- **Attention cards**: items awaiting approval, overdue field work, boundary walks requested, data fixes.
  Click a card to open the filtered board.
- **Farm status**: counts of Healthy / Monitor / Act. *Act* = z ≤ −2 vs similar farms (≥ +2 for NDWI) or an
  open high-severity action. *Monitor* = z ≤ −1.
- **Map**: switch the layer between crop health, risk score and mapping level.
- **Crop health by taluk** and the **activity feed** (latest approvals, dispatches, field checks).

### 3.2 Know the land

**Coverage & enrolment (`#/coverage`)**

- Funnel from surveyed farmers (1,246) to monitored farms.
- Mapping tiers with acres (walked boundary, GPS pin, not monitored).
- **Data readiness queue**: data checks such as "Boundary with 3–5 points". **Send to data steward** creates
  data-fix items on the board, assigned to the LRP covering each farm.
- **Villages by mapping gap**: villages ranked by acres without zone-level monitoring. **Request walk**
  sends a boundary-walk task to the LRP whose territory covers the village.

**Farmers & plots (`#/farmers`)** lists the monitored farms with status, issue, risk and last image. Click a row
to open Plot intelligence.

**Farm registry (`#/registry`)** holds all farm records, monitored or not, with filters, tier and boundary status.
Data Managers load records in bulk with `madhyast-sat import-farms` (GeoJSON; see section 9).

### 3.3 Monitor

**Exception dashboard (`#/exceptions`)**

- Filter by taluk, society or issue.
- **Risk score** = 45% anomaly + 20% persistence + 20% share of the plot affected + 15% supply weight,
  × 1.1 when the survey context matches (e.g. a reported pest problem).
- Risk map, village clusters, supply at risk by society, ranked table.
- Click a row to open its plot. Click **Send** to create a review item on the board.
- **Crop verification** lists GPS pins whose spot shows no crop canopy. Those farms get "verify location", not a crop status.

**Command centre (`#/command`)**

- Farms observed on the last pass and image-to-action latency (hours from image to dispatched task).
- Data freshness, open actions, follow-through by month.
- Health by society, latest signals, map layers including data freshness.

**Plot intelligence (`#/plot/{farm}`)**: everything about one farm.

1. **Five farmer labels**, each with its z-score:

   | Label | Index | Note |
   |---|---|---|
   | Plant Health | NDRE | |
   | Crop Vigour | NDVI | |
   | Leaf Water | NDMI | |
   | Ground Cover | FVC | |
   | Moisture Stress | NDWI | High is bad |

2. **Intra-plot map** of real 10 m Sentinel-2 cells:
   - Switch **Zone status / Index value / Change since last image**.
   - Pick the index and the image date.
   - Toggle **Management zones**, computed by season-long NDVI clustering.
3. **Plot statistics**: mean, min, max, SD, z against its own normal, z against peers.
4. **Zones table** with direction and area, and **detected patterns** (sudden drop, persistent low zone,
   stalled growth).
5. **Season trend**:
   - The farm's line against the similar-farms band.
   - Hollow points are partial (cloudy) images; diamonds are radar estimates on cloudy dates.
   - Weekly rainfall is shown underneath.

**Pull satellite data (`#/datapull`)** (Admin, Analyst, Agronomy Lead)

Plan, start and track imagery pulls. A **pull** is one request for images: a satellite, a region (or all regions)
and a date window. Every pull is recorded with who asked, why, and what it produced.

1. **Data freshness**: for each region and satellite, the date up to which the archive has been searched with no
   gaps, how many days behind that is, and the newest image. Target: **fresh** ≤ 7 days behind, **aging** ≤ 14,
   **stale** beyond that, **never** if not searched yet. **Catch up** fills in the form for that row.
2. **Plan a pull**:
   - **Catch up since last search** (default): from the freshness date (minus 3 days, for images the archive
     publishes late) to today.
   - **Choose dates**: any window up to 400 days, ending today or earlier.
   - **Advanced options**: cloud limit for this pull (blank = region setting); process new images automatically
     (untick for very large history loads, then use **Process pending images** later); run rules when the pull
     finishes (only when the window ends within the last 30 days).
   - **Reason** (required, at least 5 characters): kept in the audit trail.
   - Click **Check plan**. It shows the window, the number of search parts, images already held (never fetched
     again), farms per region, and warnings (regions with no farms, history windows, an overlapping pull still
     running). **Start pull** is enabled only after a valid plan.
3. **Pulls**: every pull, by hand, by schedule or by API. Filter by Active, Needs attention, By hand, By schedule.
   Each row shows search progress (parts done / total, failures) and images found, new and processed.
   - **Open**: each search part (region, window, tries, found, new, archive used, error) and every image the pull
     brought in, with its cloud cover, status and farms updated.
   - **Cancel** (active pulls): waiting parts are cancelled; parts already running finish and their images are kept.
   - **Retry failed** (partial or failed pulls): only the failed parts run again.
4. **Live view** of the pipeline stages and the latest job events (unchanged).
5. **Process and evaluate**: **Process pending images**, **Run rules now**, **Rebuild own-normal baselines** and
   **Fetch weather**.
6. **What has been fetched** and **Coverage by month**.

Pull status: **queued → searching → processing → completed**, or **partial** (some parts failed), **failed** (all
failed) or **cancelled**. Large windows are split into 15-day parts per region, so one archive timeout costs one
part, not the whole pull. Two pulls for overlapping windows of the same satellite and region cannot run at the same
time.

**Imagery pipeline (`#/pipeline`)** (Admin, Analyst)

- Cloud cover per pass, with the usable threshold and radar passes marked.
- Click a scene to see its processing steps and timings, farms updated and hours to action.
- Plot-level quality on the last pass (usable ≥ 70% clear pixels, partial 30–70%, cloudy < 30%).
- AOI masks by admin level, archive, jobs and schedules.
- Buttons: **Search new images** (queues a real Sentinel search) and **Run rules now**.

### 3.3a Buy

**Production outlook (`#/outlook`)**: the plot intelligence signals turned into volumes a buyer can plan on.

- **Expected this harvest**: low, expected and high volume in quintals, against a normal season.
- **Readiness**: click a tile to list its farms.

  | Readiness | Meaning | What to do |
  |---|---|---|
  | Ready to plan | Healthy, and less than 10% weaker than last year | Commit up to the low estimate |
  | Check first | Farm status Monitor, 10% or more weaker than last year, or no similar farms to compare with | Visit, then buy |
  | At risk | Farm status Act | Do not commit |
  | Not confirmed | No crop canopy at the recorded location, or no clear image | Left out of the forecast |

- **Plan a purchase**: type the quintals needed; the page lists the villages, taluks or societies that cover it, using
  low estimates only.
- **Crop strength against last year**, **harvest timing**, **supply map and table**, and **who the farmers sell to today**.
- **Farms behind the forecast**: each farm's **survey yield, last season** (processed quintals the farmer reported) next to
  the **expected** volume, and the difference. The forecast starts from the survey yield, so the difference shows this
  season's crop condition; it is not an independent check. Click an **expected** number to see its calculation step by step. "Survey too high for area" means the forecast used area instead.
- **Download (CSV)**: the farms in the current filter. The page, its API and the file carry farm IDs, never farmer names,
  and positions rounded to about 1 km.

How the forecast is made: `normal volume × (1 + season change + stress allowance)`.

- Normal volume: the yield reported in the survey, or area × the crop's benchmark (`yield_qtl_per_ha` in the crop profile)
  when none was reported or it is over 2.5 times the benchmark.
- Season change: NDVI and NDRE of the last 60 days against the same weeks last year on the same farm, limited to −20% / +5%.
- Stress allowance: −5% for status Monitor, −15% for Act.
- Range: ±15%, plus 8 points for each missing item (walked boundary, reported yield, image in the last 30 days, last year's images).

These percentages are expert assumptions (`ASSUMPTIONS` in `outlook.py`). They are **not calibrated** against weighed
harvests, so use the forecast as a guide and not as a contract quantity. It covers only farms the satellite can locate.

### 3.4 Act

**Workflow board (`#/workflow`)**

Six columns: **New → In review → Approved → In field → Verified → Closed**. Three kinds of card: crop action
(from a rule), boundary walk, data fix.

```mermaid
stateDiagram-v2
  [*] --> new: rule fires / manual send
  new --> in_review: Start review
  in_review --> approved: Approve (agronomist)
  new --> approved: auto-approve (low/medium priority, fresh data, high confidence)
  approved --> in_field: Send to LRP (auto-dispatch by territory)
  in_field --> verified: LRP records "confirmed"
  in_field --> rejected: LRP records "not found"
  verified --> closed: Close (agronomist)
```

- **Needs approval (FR-AI-01)**: high priority, low confidence, or stale data (last clear image older than
  12 days; the card then says **Scout first**). Everything else is approved and dispatched automatically.
- **Dispatch** goes to the LRP whose territory is the most specific match for the farm (village over taluk
  over district). You can reassign by hand.
- **Due date (SLA)** comes from the rule; default High 2, Medium 5, Low 10 days.
- **Escalation** (hourly check): overdue items go to the FPO manager whose territory covers the farm (level 1),
  then to the agronomy lead 2 days later (level 2). Each one is notified: by WhatsApp when their user has a
  phone number, otherwise through the organisation's webhook. The card's history names who was notified.
- **Verified** cards show the geo-fence distance, the photos and **PoP credit**. PoP credit (FR-SAT-13) is given
  only when the LRP captured a location within 100 m of the farm; otherwise the card says it was withheld.
- An item in *Verified* waits for a person to close it; the rule engine never auto-clears it.
- Each card keeps a full history and the rule's **evaluation trace**, which shows why it fired.

**Field & farmer app preview (`#/field-preview`)** shows four cards built from live board items: the LRP task
card, the farmer WhatsApp card, the stale "scout first" card and the boundary-walk card. Switch
**ಕನ್ನಡ / English**. The Kannada text is a draft for agronomy review.

### 3.5 Govern

**Rule engine (`#/rules`)**: see section 5.

**Rule calibration (`#/calibration`)**

- Active rule set, number of field checks, overall precision, share of high-priority items checked.
- Per-rule precision and recall, with proposed changes from open drafts.
- Monthly precision chart and re-validation timeline.
- A rule whose precision falls below 0.65 is flagged for review.
- Numbers appear as LRPs record field checks.

**Regions & crops (`#/config`)**: see section 6.

**Requirements (`#/requirements`)** lists all 32 requirements (17 FRS + 15 proposed) with behaviour, acceptance test
and live status: 23 implemented, 8 partial, 1 planned. Each links to its screen.

---

## 4. The field app (LRP)

The same app runs in a phone browser (`/field`) and as the Android app **Madhyast Field** (section 8). It
works offline: anything not yet sent is kept on the phone as a **draft**.

### 4.1 Home screen

- **Register new farmer**
- **Find a farmer**: search by name or farmer/farm ID. Use it to update details or re-walk a farm.
- **Drafts on this device**, and **Submit all drafts that are complete** when back online.
- **My field tasks**: work assigned to you, with due date, **OVERDUE** and **scout first** markers.

### 4.2 Register a farmer (7 steps)

| Step | What you enter |
|---|---|
| 1. Farmer | Name, age, gender, mobile number (optional), society / FPO, consent |
| 2. Location | District, taluk, village. **Use my location** takes a GPS pin; its accuracy is shown |
| 3. Land & crop | Acres, number of plants, intercrops (e.g. pepper), irrigation source |
| 4. Practices & schemes | Problems faced, practices, government schemes |
| 5. Sales | Form sold (raw / processed), buyer type (trader, FPC/FPO, …) |
| 6. Walk the perimeter | The farm boundary (see 4.3) |
| 7. Review & submit | Check everything, then **Submit** |

After **Submit**, the result screen shows:

- the farmer ID (`MDY-YYYYMMDD-XXXXXX`),
- the boundary check (FR-GIS-04),
- whether the farm is now **monitored by satellite** and at which tier.

Within minutes the farm's satellite history, including 10 m grids, is backfilled from images already
processed.

### 4.3 Walk the perimeter

**Walk with GPS** (phone):

1. Stand at a corner of the farm and tap **Start walking**.
2. Walk slowly along the boundary with the phone in your hand. The screen stays on while you walk.
3. The map draws your path. The tiles show points, distance, area (acres) and GPS accuracy.
4. Finish close to where you started and tap **Finish**. The app takes one last fix as the closing point.

**Tap on map** (computer, or when GPS is poor): tap the corners in order on the satellite map.

What the system does with a walk:

| Check | Rule |
|---|---|
| Poor GPS fixes | Points worse than ±25 m are ignored |
| Standing still | Points closer than 2 m to the previous point are dropped |
| Closing the loop | If the end is within 25 m of the start, the boundary is closed automatically |
| Minimum shape | At least 6 corners and at least 0.008 ha (≈ 0.02 acre) |
| Self-crossing | Small loops are removed if at least 95% of the area is kept; otherwise the walk is rejected |
| Existing boundary | A bad re-walk never replaces a good boundary |

If the walk is rejected, the result says why. Tap **Continue walking** or walk again.

### 4.4 Do a field check (assigned task)

1. **My field tasks** → open the task. The task card shows:
   - **Where**: the zone map with the affected 10 m cells.
   - **How much**: the share of the plot affected.
   - **By when**: the due date.
   - **Why**: the rule's reason, in plain words.
2. **Record field check** → choose the outcome:
   - **Confirmed**: the issue is there. The card goes to *Verified*. You get PoP credit if your location was captured within 100 m of the farm.
   - **Not found**: the issue is not there. The card is *Rejected*, and this counts against the rule's precision.
3. Add notes, tap **Capture location** (within 100 m of the farm for PoP credit), add photos taken on this visit
   (they are shrunk on the phone before upload), then **Save**. Only photos you uploaded yourself, for this
   task, are accepted.

---

## 5. Rule engine and governance

Rules decide when a farm needs attention. They are data, not code: you change them in the console
(`#/rules`) or the API, with no deployment.

### 5.1 What a rule contains

| Part | Example |
|---|---|
| **When** (condition) | NDRE drop ≥ 0.06 in 10 days **and** ≥ 3 days with humidity > 90% |
| **Scope** | Crops, regions, areas, farm tiers, crop stages (e.g. `monsoon`), months, minimum clear-pixel share, maximum data age |
| **Fallback** | What to use when images are cloudy (e.g. weather-only) |
| **Action** | Title, advice, priority, due days, channels (`lrp_app`, `whatsapp`, `log`) |
| **Lifecycle** | Persist N images, cooldown days, clear after N quiet evaluations, expire after N days |

Conditions use three-valued logic: true, false, or **unknown** (missing data). Unknown never fires an alert.
Every firing stores the full trace: each condition, its value, threshold and result.

Metrics include index value, change over N days, z vs own normal, z vs similar farms, trend, share of the plot
affected (10 m cells), weather sums and counts, data age and farm attributes.
[RULE_ENGINE.md](RULE_ENGINE.md) has the full catalogue.

### 5.2 Live arecanut rules (v2026.4)

| Code | Detects |
|---|---|
| R-KOL-02 | Koleroga risk (NDRE drop + wet spell, monsoon) |
| R-NUT-01 | Nitrogen stress (GNDVI low vs peers on 3 images, fertiliser windows) |
| R-WAT-03 | Water stress (NDMI low + dry days, post-monsoon / dry season) |
| R-DRN-04 | Waterlogging (NDWI high + heavy rain) |
| R-YLD-05 | Yellow leaf disease suspected (90-day GNDVI decline + low NDRE) |
| R-HRV-06 | Late harvest proxy (NDVI high vs peers at harvest, walked farms only) |
| R-DQ-01 | No clear image for 25 days |
| R-DQ-02 | No areca canopy at the mapped spot (crop rules paused for that farm) |

### 5.3 Changing rules: two-person approval

```mermaid
stateDiagram-v2
  [*] --> draft: New draft (clone live set or template)
  draft --> in_review: Submit (must validate)
  in_review --> draft: Reject (comment required)
  in_review --> approved: 2 approvals, neither the author nor the submitter
  approved --> live: Activate (old live set retired)
  live --> retired: another set activated
  retired --> live: Roll back
```

1. **Rule Author**: **Rule engine → New draft rule set**. Give it a label (e.g. `v2026.5`) and start from the live set.
2. Edit a rule's JSON and click **Save rule**. Invalid values are rejected with the reason.
3. **Simulate** the draft against the live set on past images. It shows firings, farms, overlap and
   precision/recall against field checks.
4. **Try a rule on a farm** to see one rule's full explanation for one farm and date.
5. **Submit for review**.
6. Two **approvers** (different people, neither the author) approve; the second clicks **Activate**.
7. Every step is in the audit log. A retired set can be rolled back in one step.

Engine settings per rule set: baseline period, cohort fields and minimum cohort size, canopy guard, weather lag.
Index formulas (band maths) can be edited as well.

---

## 6. Regions, crops and programmes (any region, any crop)

The platform is not tied to Karnataka or arecanut. In **Regions & crops (`#/config`)**:

1. **Region**: name, boundary and admin levels (e.g. district › taluk › village); a span limit of 30° applies.
2. **Crop**: code, name, canopy profile (e.g. expected NDVI for a healthy canopy).
3. **Crop calendar**: stages per region (e.g. `monsoon`, `harvest`) with start and end dates. Rules refer to
   stages, so the same rule works in another region with a different calendar.
4. **Programme**: regions × crops with its own live rule set, approvers and LRP territories. Start its rules
   from the `generic` or `arecanut` template, or clone another programme.

Then import farms (GeoJSON) or register them with the field app. The pipeline picks the new area up on its
next run. [ONBOARDING_A_REGION_AND_CROP.md](ONBOARDING_A_REGION_AND_CROP.md) walks through it.

---

## 6a. Adding a region, and seeing raw data

**New region** (Regions & crops → Regions → Add region):

1. **Country**: type to search. District and village lists are loaded for India only; for other countries paste the boundary.
2. **District**: type the name and pick it. The **state** fills by itself.
3. **Villages** (optional): pick one or more. Leave empty to take the whole district.
4. The boundary, name and code fill by themselves. Click **Save region**. Images for the last 120 days are then fetched.

Farms registered inside the region are matched to these images automatically. Rule alerts also need a **programme**
that covers the region. The crop **code** is filled from the crop name.

Boundary data: [geoBoundaries](https://www.geoboundaries.org) India ADM1 (2011, CC BY 2.5 IN), ADM2 (2021, ODbL 1.0),
ADM5 (2011, ODbL 1.0). These are not official Survey of India boundaries. Some villages have no district (454 of
649,708) and do not appear in any district's list.

**Raw data.** There is no folder of images: the satellite files stay in the public archive and are read from there.

| You want | Where |
|---|---|
| Band files (GeoTIFF) of one image | Pull satellite data → **Open** a pull → **Files** on the image row |
| Farm values of a pull (CSV) | Same window → **Download farm values (CSV)** |
| Everything stored | Database tables `scene`, `farm_observation`, `farm_index_stat`, `farm_cell_grid`, `weather_daily` |

## 7. Satellite data pipeline (runs by itself)

New images are found, processed and turned into work without anyone pressing a button.

| Schedule | Job | What it does |
|---|---|---|
| Every 6 h | `ingest_scenes` (Sentinel-2) | Opens a catch-up pull: from the freshness date to today, in 15-day `pull_chunk` parts |
| Every 12 h | `ingest_scenes` (Sentinel-1) | Same for radar (sees through cloud) |
| Daily | `fetch_weather` | NASA POWER rain, humidity, temperature per 0.5° cell |
| Per new scene | `process_scene` | Cloud mask, per-farm indices, 10 m cell grids, quality flags, step timings |
| After each recent scene | `evaluate_rules` | Runs the live rule set; only for images from the last 30 days |
| Daily | `evaluate_rules` | Full daily rule run; also lets alerts clear or expire |
| Weekly | `compute_baselines` | Own-normal baselines per farm and time of year |
| Daily | `expire_alerts` | Expires alerts past their lifetime |
| Every 5 min | `dispatch_notifications` | Sends task notifications |
| Hourly | `escalate_overdue` | SLA escalation |
| On farm registration or new boundary | `backfill_farm` | Fills the new farm's history from processed images |

How it behaves:

- **No login needed.** Images come from Microsoft Planetary Computer and Element 84 Earth Search, read in place
  (cloud-optimised GeoTIFFs). Copernicus Data Space is optional; see
  [DATA_SOURCES_AND_ACCOUNTS.md](DATA_SOURCES_AND_ACCOUNTS.md).
- **Idempotent.** A scene already in the catalogue is never processed twice.
- **Scene flags**: usable ≤ 40% cloud, partial 40–70%, cloudy > 70%. Cloudy dates use radar estimates,
  calibrated on real radar–optical pairs.
- **Old images do not raise alerts.** History loaded for a new area (e.g. last season) builds baselines and
  trends but does not create work items. Live rule runs (scheduled, console button or `madhyast-sat evaluate`) accept
  only dates in the last 30 days; use **Simulate** for history.
- **Reliable queue.** A failed job retries with backoff and is marked *dead* after its last attempt. A job whose
  worker disappears is put back in the queue after 30 minutes. All of
  this shows under **Imagery pipeline → Jobs**.
- To change timing, use `PATCH /v1/schedules/{name}` (Admin).

Data loaded in the UAT snapshot:

| Data | Amount |
|---|---|
| Farmers | 1,246 (from the survey) |
| Monitored farms | 95 |
| Satellite scenes | 325 real Sentinel-2/Sentinel-1 scenes, June 2025 – November 2026 |
| Farm observations | 3,051 |
| Own-normal baselines | 2,124 (all 95 farms) |
| Weather | Daily NASA POWER |

---

## 8. Android app: Madhyast Field

The Android app wraps the field app with the map library built in. It runs the same flows: registration,
walk the perimeter, tasks and field checks.

### 8.1 Install on a phone (UAT build)

The ready-made app file is:

`satellite-platform/mobile/dist/Madhyast-Field-1.0.0-debug.apk` (about 5 MB)

1. On the computer, start the server for phones:
   ```bash
   scripts/run-local.sh --lan
   ```
   It prints `Android app : server address http://<your-ip>:8080`.
2. Copy the APK to the phone by USB, Google Drive or email to yourself, and open it. Allow **Install unknown
   apps** for that source when Android asks.
   With USB debugging on, you can install it directly instead:
   ```bash
   ~/.local/android-sdk/platform-tools/adb install -r mobile/dist/Madhyast-Field-1.0.0-debug.apk
   ```
3. Open **Madhyast Field**. On the sign-in screen, enter the **Server address** printed in step 1, e.g.
   `http://192.168.1.20:8080`. The phone must be on the same Wi-Fi.
4. Pick an LRP user. Allow **Location** (and **Camera** for photos) when asked.
5. Register a farmer and walk the perimeter as in section 4.

The address is remembered. To change it, sign out and edit it.

### 8.2 Rebuild the app after changes

```bash
cd satellite-platform/mobile
npm install            # first time only
npm run apk:debug      # copies the field app into the app and builds the APK
```

The APK is written to `mobile/android/app/build/outputs/apk/debug/app-debug.apk`. You need the JDK 21 and the
Android SDK at `~/.local/android-sdk`, both already installed on this Mac.

### 8.3 Release build (for Play Store or wide rollout)

1. Create a signing key once and keep it safe; losing it means you can never update the app:
   ```bash
   keytool -genkey -v -keystore madhyast-release.keystore -alias madhyast -keyalg RSA -keysize 2048 -validity 10000
   ```
2. Create `mobile/android/keystore.properties` (never commit it):
   ```
   storeFile=../../madhyast-release.keystore
   storePassword=...
   keyAlias=madhyast
   keyPassword=...
   ```
3. Run `npm run apk:release`.
4. Before release:
   - Point the app at the production **https** server.
   - Release builds already block plain-http traffic and WebView debugging, and keep app data out of backups.
     Debug builds allow http so they can reach the UAT laptop.
   - Raise `versionCode` / `versionName` in `android/app/build.gradle`.

### 8.4 iPhone

The app is ready for iOS through the same Capacitor project, but building it needs full Xcode, which is not
installed on this Mac. Until then, iPhone users can use the browser field app with `--https` and **Add to
Home Screen**.

### 8.5 Known limits of the Android build

- GPS recording needs the screen on (the app keeps it awake while walking). Background GPS with the screen off
  is a later step.
- The map needs a data connection to load satellite tiles. Forms and walks work offline and are saved as drafts.

---

## 9. Operations and administration

| Task | How |
|---|---|
| Reset to clean UAT data | `scripts/run-local.sh --reset` |
| Logs | `.localdb/worker.log` (worker), `.localdb/postgres.log` (database). Every API response has an `X-Request-Id` header |
| Run rules now | Console: **Imagery pipeline → Run rules now**. CLI: `madhyast-sat evaluate` |
| Search new images now | Console: **Imagery pipeline → Search new images**. CLI: `madhyast-sat ingest` |
| Add a user | `madhyast-sat create-user <id> --name "..." --roles field_officer --areas Sagar` |
| Import farms | `madhyast-sat import-farms farms.geojson` (or `POST /v1/farms/import`) |
| API | http://localhost:8080/docs: every screen uses the same `/v1` API |
| Production deployment | [ARCHITECTURE.md](ARCHITECTURE.md) and `infra/terraform` (Cloud Run, Cloud SQL with PostGIS, Cloud Scheduler) |

---

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| Android app says "Enter the server address above to sign in" | Type `http://<computer-ip>:8080` in **Server address** |
| Android app cannot reach the server | Start with `--lan`, keep the phone on the same Wi-Fi, and check the Mac firewall allows incoming connections for Python |
| Walk rejected: "not closed" | Finish within 25 m of the start point, or tap **Continue walking** back to the start |
| Walk has few points | Wait for GPS accuracy under ±25 m before **Start walking**; walk slowly |
| Field check refused: outside geo-fence | Capture the location within 100 m of the farm |
| A photo link says it has expired | Photo links last one hour. Reopen the item to get a fresh link |
| A farm shows "verify location" | The mapped spot has no crop canopy. Walk the boundary to fix it |
| Precision/recall empty | They appear after LRPs record field checks |
| Screen looks out of date after an update | Reload the page (the app is served with no-cache) |
| A job failed | **Imagery pipeline → Jobs** shows the error. It retries by itself |

---

## 11. Related documents

- [UAT_GUIDE.md](UAT_GUIDE.md): step-by-step test scenarios
- [V2_ALIGNMENT.md](V2_ALIGNMENT.md): how each v2 design screen maps to the console
- [RULE_ENGINE.md](RULE_ENGINE.md): full rule format and metric catalogue
- [ONBOARDING_A_REGION_AND_CROP.md](ONBOARDING_A_REGION_AND_CROP.md): adding regions and crops
- [DATA_SOURCES_AND_ACCOUNTS.md](DATA_SOURCES_AND_ACCOUNTS.md): imagery and weather sources, accounts
- [ARCHITECTURE.md](ARCHITECTURE.md): system design and deployment
