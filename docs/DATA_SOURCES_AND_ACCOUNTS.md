# Data sources and accounts

**Short answer: no login is needed to pull actual images.** Everything below was tested from this codebase on
28 Nov 2026 against the Shivamogga area of interest.

| Source | Data | Account needed? | Used for | Status in code |
|---|---|---|---|---|
| Microsoft Planetary Computer | Sentinel-2 L2A (10 m), Sentinel-1 RTC (radar), Landsat | **No.** Anonymous SAS tokens. Optional free subscription key raises rate limits | Primary imagery | Live, tested |
| Earth Search (Element 84, AWS Open Data) | Sentinel-2 L2A collection 1 | **No** | Automatic failover | Live |
| NASA POWER | Daily rain, humidity, temperature | **No** | Koleroga, water stress, drainage rules | Live, tested |
| Copernicus Data Space Ecosystem (ESA) | Sentinel-1/2/3 originals, openEO | **Yes, free.** Username + password | Third failover, long-term archive | Built; needs credentials |
| NASA Earthdata | NISAR L-band radar (sees under canopy) | **Yes, free.** Token | Future: canopy structure | Setting reserved |
| Google Earth Engine | Everything | Yes. **Commercial use needs a paid licence** | Not used | Deliberately avoided |

## Accounts to create (recommended, all free)

Create these yourself. Store the values only in Secret Manager (production) or `.env` (local). Do not share
them in chat or commit them.

1. **Copernicus Data Space Ecosystem.** Register at https://dataspace.copernicus.eu.
   - Gives a second, independent source if Microsoft or AWS has an outage.
   - Set `MSAT_CDSE_USERNAME`, then store the password in secret `madhyast-sat-cdse-password`.
   - Add `cdse` to `MSAT_IMAGERY_PROVIDERS`.
2. **Planetary Computer subscription key** (optional). Sign in at https://planetarycomputer.microsoft.com and
   request a key.
   - Only needed if you hit anonymous rate limits at a few thousand farms.
   - Secret: `madhyast-sat-pc-subscription-key`.
3. **NASA Earthdata** (later). Register at https://urs.earthdata.nasa.gov when NISAR data is wanted.

## Accounts that are not about imagery but are needed to go live

| Account | Why | Cost |
|---|---|---|
| Google Cloud project with billing | Cloud SQL, Cloud Run, Scheduler | Pay as you go (Cloud SQL HA is the main cost) |
| Identity provider (Google Identity Platform recommended) | Staff and LRP logins (OIDC) | Free tier covers this scale |
| Meta WhatsApp Business (Cloud API) | Alerts to LRPs; farmer messages need consent | Per-conversation charges; templates need Meta approval |

## Licences

- **Sentinel (Copernicus):** free and open, attribution required: "Contains modified Copernicus Sentinel data
  [year]".
- **NASA POWER:** free; cite NASA Langley Research Center POWER Project.
- **Earth Engine:** not used because commercial use requires a paid licence.
