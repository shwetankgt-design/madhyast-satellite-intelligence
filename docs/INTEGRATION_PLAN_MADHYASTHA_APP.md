# Plan: connect the Madhyastha app (farmer and FPO data) to Satellite Intelligence

Status: proposal, nothing built. Source reviewed: `arecanut-agent-team` main, 28 Nov 2026.

## 1. What exists

| | Madhyastha app (arecanut-agent-team) | Satellite platform (this repo) |
|---|---|---|
| Role | System of record for the farmer survey (62 fields) and FPO consultations | Satellite monitoring, rules, workflow board |
| Stack | React + Capacitor, FastAPI, SQLite/Postgres | Web console, FastAPI, PostgreSQL + PostGIS |
| Farmer key | `farmer_id`, e.g. `NCCF/KA/0001` | `farm.external_id`, same format (survey extract) |
| Boundary | `farmer_plot.boundary`: JSON `[{lat,lng}]`, method draw / excel / gps, several plots per farmer | `farm.boundary` polygon, one per farm, FR-GIS-04 check |
| Users | Own login (JWT, roles, catalogue access) | Own roles and territories |

The two share the farmer ID, so no matching problem. The survey app stays the only place where farmer data is
typed. The satellite platform becomes a read-only consumer of it.

## 2. Decision to confirm first

**One-way feed, survey app to satellite platform.** The app is not changed and does not call the satellite API.
Reasons: it is the system of record, its team owns its release cycle, and a one-way feed cannot corrupt survey data.
The alternative (the app writes to both) needs changes in its offline sync and is not recommended.

## 3. Phases

### Phase 1: read-only sync (about 1 week)
1. **Service account in the survey backend** with read access to submitted surveys and plots (needs your team:
   I cannot create users on the Azure/GCP backends).
2. **Importer job** `sync_madhyastha` in this repo, scheduled every 30 minutes:
   - Pull surveys changed since the last run (`updated_at` cursor, stored in the schedule payload).
   - Map to farmer, farm and attributes (table in section 4).
   - Convert each `farmer_plot` boundary to a polygon and run it through the existing `check_boundary`.
     A bad boundary never replaces a good one (already enforced).
   - Upsert on `farmer_id`. Never delete; a survey marked removed deactivates monitoring.
3. **Audit and idempotence:** each run writes an `audit_log` entry with created, updated and rejected counts.
   Rejected rows are listed on the Coverage screen's data readiness queue.
4. **Switch off my registration flow** for production: the field app and its `/v1/field/registrations` stay for
   UAT only (feature flag `MSAT_FIELD_REGISTRATION=false`).

### Phase 2: FPO data (about 1 week)
1. Pull FPO consultations (society, taluka, villages covered, member counts).
2. Link societies to farmers through `society_name`, so Today and Command centre group health by society using
   the app's society master rather than the survey extract.
3. Show FPO consultation status on the society row of the Coverage screen.

### Phase 3: close the loop to the LRP (about 1 week, decision needed)
Two options, pick one:
- **A (recommended):** LRPs keep using the Madhyastha app for surveys and the satellite console/field app for
  satellite tasks. Two apps, one farmer ID, no change to the survey app.
- **B:** add a "Satellite tasks" screen inside the Madhyastha app that calls the satellite API. Needs changes
  in the survey app (its owners) and a shared login.

### Phase 4: single sign-on
Both systems use an OIDC identity provider (the satellite platform already supports it). Map survey roles to
satellite roles and territories (district and taluk from the survey user's mapping).

## 4. Field mapping (first cut, to be confirmed against a sample export)

| Survey app | Satellite platform |
|---|---|
| `farmer_survey.farmer_id` | `farm.external_id`, `farmer.external_id` |
| `farmer_name`, `mobile_no`, `gender`, `age` | `farmer.*` (phone only with consent) |
| `district`, `taluka`, `village` | `admin_path` (resolved by name) |
| `society_name` | `society` |
| total area, number of plants, intercrops, irrigation | `farm.area_ha`, `plants`, `intercrops`, `irrigation_source` |
| `farmer_plot.boundary` (method gps or draw) | polygon, `boundary_source` |
| GPS location (when no boundary) | `farm.gps`, quality from accuracy |
| `survey_year`, `status` (draft or submitted) | `survey_status`; drafts are ignored |

Multiple plots per farmer: Phase 1 monitors the **largest valid plot** as the farm and keeps the rest in
`attrs.plots`. Per-plot monitoring needs a schema change (separate decision).

## 5. Risks and open questions

1. **Backend access.** The live backend is on Azure and, per the repo, nobody on the project has Azure access;
   the GCP test API is reachable. Which one does the satellite platform read from?
2. **Personal data.** Surveys hold Aadhaar and bank numbers. The importer must not read them. Ask for a
   restricted export view without these fields.
3. **API fit.** Their list endpoints are paged and per-user. A dedicated "export since cursor" endpoint is
   cleaner; adding it is a small change in their backend (their team).
4. **Plot identity.** Confirm that `NCCF/KA/xxxx` IDs match between the two systems for the 1,246 survey farmers.
5. **Their unmerged branches** (CR-24, CR-28) will change the FPO tables; Phase 2 waits for them.
6. **Release signing key** for the Madhyastha APK is not in the repo; needed for a release build.

## 6. What I need from you

- Yes or no on the one-way feed (section 2).
- Option A or B for Phase 3.
- Which backend to read from, and an account with read-only access (you create it; I never handle passwords).
- A sample export of 5 farmers with plots, with sensitive fields removed, to confirm the mapping.
