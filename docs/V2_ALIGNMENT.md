# Alignment with the Satellite Intelligence v2 design

The v2 design (`satellite.html` on the demo site) is now part of the working application. Each v2 screen is a
console screen fed by real data: survey farmers, real Sentinel-2 and Sentinel-1 images, and NASA POWER weather.
Nothing on these screens is simulated. Where the data is not there yet, the screen says so.

| v2 screen | Console route | What is real now | Not yet / note |
|---|---|---|---|
| Today | `#/today` | Attention cards from the workflow board; farm status (Healthy/Monitor/Act) from z-scores vs similar farms; map layers (health, risk, mapping level); health by taluk; activity feed | — |
| Coverage & enrolment | `#/coverage` | Funnel from survey to monitoring; mapping tiers with acres; data readiness queue (X-15) with one-click data-fix items; villages ranked by acres without zone-level monitoring; boundary-walk requests routed to the LRP covering the village | — |
| Farmers & plots | `#/farmers` | Explorer of monitored farms with status, issue, risk, last image; all 1,246 records in `#/registry` | — |
| Exception dashboard | `#/exceptions` | Risk score (anomaly, persistence, 10 m area hit, supply), survey context weighting, village clusters, supply at risk by society, ranked table, send to workflow; crop verification by canopy consistency | Full-year S1+S2 crop classifier is phase 2 |
| Command centre | `#/command` | Farms observed on the last pass, image-to-action latency, freshness, open actions, follow-through by month, health by society, latest signals, map layers incl. data freshness | Follow-through fills as LRPs verify actions |
| Plot intelligence | `#/plot/{farm}` | Five farmer labels with z; real 10 m Sentinel-2 cells (zone status, index value, change since last image); management zones (season-long NDVI k-means); plot statistics (mean/min/max/SD, z own, z peers); zones table with direction and area; detected patterns (sudden drop, persistent low zone, stalled growth); season trend with similar-farm band, partial images hollow, radar estimates (regression calibrated on real radar–optical pairs), weekly rainfall | z own appears after one season of images; chali harvest model needs maturity samples (proxy rule shown) |
| Imagery pipeline | `#/pipeline` | Cloud cover per pass with usable threshold and radar markers; real per-step processing times; plot-level quality on the last pass; scene catalogue with farms updated and hours to action; AOI masks by admin level; archive; jobs and schedules | Raw scenes are not copied (read from the public archives) |
| Workflow board | `#/workflow` | Six stages; crop actions, boundary walks, data fixes; FR-AI-01 approvals (agronomist); dispatch to the LRP with the most specific territory; SLA due dates; escalation to FPO manager then agronomy lead; geo-fenced field checks with photos; PoP credit on verification; full history and evaluation trace | PoP calendar write-back waits for that system's API |
| Field & farmer app | `#/field-preview` and `/field` | LRP task card with zone map, where / how much / by when / why, geo-fence; farmer card in Kannada and English; stale "scout first" card; boundary-walk card; the field app itself runs task cards and field checks (outcome, notes, GPS, photos) | Kannada text is a draft for agronomy review; native Android build and offline map tiles are separate steps |
| Rule calibration | `#/calibration` | Active set, field checks, overall precision, high-priority check share; per-rule precision/recall and proposed changes from open drafts; monthly precision chart; re-validation timeline | Numbers fill as LRPs record checks |
| Requirement detail | `#/requirements` | All 17 FRS + 15 proposed additions with behaviour, acceptance and live implementation status (23 implemented, 8 partial, 1 planned) | — |

Also from v2: global search (farmer, village, item), "How to read this screen" panels, FR tags on every screen,
home link to the Madhyast landing page, light and dark themes.

## Definitions used (same as v2)

- **Farmer labels:** Plant Health (NDRE), Crop Vigour (NDVI), Leaf Water (NDMI), Ground Cover (FVC), Moisture
  Stress (NDWI; high is bad).
- **Status:**
  - Act: z ≤ −2 vs similar farms (≥ +2 for NDWI), or an open high-severity crop action.
  - Monitor: z ≤ −1.
  - Otherwise Healthy.
  - Farms whose mapped spot shows no crop canopy get "verify location" instead of a crop status.
- **Risk:** 45% anomaly + 20% persistence + 20% share of the plot affected + 15% supply weight, ×1.1 for matching
  survey context.
- **Scene flags:** usable ≤ 40% cloud, partial 40–70%, cloudy > 70%.
- **Plot flags:** usable ≥ 70% clear pixels, partial 30–70%, cloudy < 30%.
- **Stale:** last clear image older than 12 days (configurable 10–15). The item becomes "Scout first" and needs
  approval.
- **SLA:** rule due days, defaulting to High 2, Medium 5, Low 10 days. Overdue items go to the FPO manager, and
  after 2 more days to the agronomy lead.
