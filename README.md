# affordable-housing-data

Public JSON files about affordable rental housing in the United States: HUD-assisted apartments, public housing, tax credit (LIHTC) properties and public housing authorities. An Android app that helps people find affordable apartments reads these files.

This is an independent project. It is not affiliated with HUD or any government agency. The files are processed copies of the public data listed under [Sources](#sources), and may be incomplete or out of date. They do not show vacancies or whether a waiting list is open.

## Published files

GitHub Pages serves `docs/` on the `main` branch:

- https://jinhom6225.github.io/affordable-housing-data/v1/index.json
- `https://jinhom6225.github.io/affordable-housing-data/v1/states/<ST>.json`, for example `states/CA.json`
- https://jinhom6225.github.io/affordable-housing-data/v1/zips.csv

JSON is compact UTF-8. `generatedAt` is when that file last changed, not when it was last checked.

### index.json

`schemaVersion` (1), `generatedAt` (ISO 8601, UTC) and `states`, a list of:

| Key | Meaning |
|---|---|
| `state` | Two-letter code: 50 states, DC and the territories that have data |
| `file` | Path of the state file, relative to `v1/` |
| `bytes`, `sha256` | Size and checksum of the state file |
| `count` | Number of places |
| `counts` | `subsidized`, `publicHousing`, `lihtc` (places by kind) and `phas` |
| `bbox` | `[minLat, minLon, maxLat, maxLon]` of the places, or of the housing authorities if the state has no places |

### `states/<ST>.json`

`schemaVersion`, `generatedAt`, `state`, `places` (sorted by `id`) and `phas` (sorted by `code`).

Each place:

| Key | Meaning |
|---|---|
| `id` | `mf:`, `ph:` or `lihtc:` followed by the HUD id |
| `kind` | `subsidized`, `publicHousing` or `lihtc` |
| `name`, `address`, `city`, `state`, `zip` | Text; `address`, `city` and `zip` are `""` if unknown |
| `lat`, `lon` | Coordinates, up to 5 decimals |
| `group` | `elderly`, `disabled`, `family` or `null` |
| `units`, `assistedUnits`, `lowIncomeUnits` | Number of homes or `null` |
| `yearPlacedInService` | Year or `null` (LIHTC only) |
| `phone` | Ten digits or `null` |
| `phoneSource` | `site`, `mgmt` (management company) or `null` |
| `mgmtName` | Management company or `null`; also `null` if the name does not look like an organisation |
| `alsoLihtc` | `true` if a tax credit record for the same building was folded into this place |
| `phaCode` | `code` of the housing authority or `null` (public housing only) |

Each housing authority: `code`, `name`, `phone`, `address`, `city`, `state`, `zip`, `lat`, `lon`, `voucherUnits`, `programType`. `phone`, `voucherUnits` and `programType` can be `null`.

### zips.csv

No header: `zip,lat,lon,state`, coordinates with 4 decimals. The state comes from the HUD records with the same ZIP code, else the same first three digits, else the nearest record. PO box ZIP codes and others without a Census area are missing.

## How the data is made

- Tax credit records are folded into a subsidized place, or else a public housing place, at the same address and ZIP code, or within 50 m with a matching name. The match is automatic and sometimes wrong. Different phases of one complex can end up as one place.
- Subsidized places without active assistance and tax credit places that HUD marks as no longer monitored (`NONPROG`) are left out, because their rent may be ordinary. The run statistics count them as `ended`.
- Records without a name, state or coordinates are left out.
- Places more than 100 miles from every ZIP code of their own state are left out, because HUD gives a few the position of another state. The run statistics list them under `misplaced`.
- Columns for the names and e-mail addresses of contacts are never requested from HUD. Its column for the management organisation also holds some names of private landlords; those are removed.

## Guards

A run fails and leaves every published file as it was if:

- a layer cannot be downloaded completely or is empty
- a state has no places, or fewer than 70% of its previous number (a state that only has housing authorities passes if it had no places before)
- a national total by kind, or the ZIP table, falls below 70% of its previous size
- the published `index.json` is missing or unusable while state files exist
- a record contains an e-mail address

If a drop in one state is real, accept it for one run with `--accept-drop ST` (repeatable), or with the `accept_drop` input of the workflow, for example `AS MP`. A state with no data left is removed from the index and its file is deleted. The national guards still apply.

## Automation

- `build-states.yml` runs only from the `main` branch, on the 3rd of each month at 03:37 KST (18:37 UTC on the 2nd) and on demand. It runs the tests, builds the files, commits `docs/` if something changed and sends a Telegram notice for every run.
- `keepalive.yml` re-enables both workflows weekly, because GitHub pauses schedules after 60 days without activity.

Repository secrets, added by the owner under Settings > Secrets and variables > Actions: `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Without them a run only logs a warning. No API key is needed.

## Run locally

Python 3.12 or later, standard library only. Download and unzip the [2024 ZCTA Gazetteer file](https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_zcta_national.zip) into a folder outside this repository first.

```
python3 -I -m unittest discover -s tests
python3 -I scripts/build_states.py --gazetteer /path/to/2024_Gaz_zcta_national.txt --verbose
```

The build takes about two minutes and updates `docs/`. Use `--docs DIR` to write somewhere else.

## Sources

HUD Open Data, https://hudgis-hud.opendata.arcgis.com/

- Multifamily Properties - Assisted: https://hudgis-hud.opendata.arcgis.com/datasets/f4721da932a94b218bdb5a861fd7429e
- HUD Section 202 Properties: https://hudgis-hud.opendata.arcgis.com/datasets/822a5ca2f29e4ecb8ffd80b90c89b729
- Low-Income Housing Tax Credit Properties: https://hudgis-hud.opendata.arcgis.com/datasets/810ccb34dd464ec4ad4697d35fff21a5
- Public Housing Authorities: https://hudgis-hud.opendata.arcgis.com/datasets/3d6ef39026b94eb59ddb7ce28eb0b692
- Public Housing Developments: https://hudgis-hud.opendata.arcgis.com/datasets/5c96143f79c940a0a8cedae99a1ac562

U.S. Census Bureau, 2024 Gazetteer Files (ZIP Code Tabulation Areas): https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html
