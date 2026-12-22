# Test fixtures

Captured 2026-12-22 from public endpoints (no API key). All fixtures come from
one command, run from the repo root with an existing empty directory outside the
repo (it receives the gazetteer zip):

```
python3.12 -I tools/capture_fixtures.py DOWNLOAD_DIR
```

`BASE` = `https://services.arcgis.com/VTyQ9soqVukalItT/arcgis/rest/services`

| Fixture | Source URL |
|---|---|
| `multifamily_page.json` | `BASE/MULTIFAMILY_PROPERTIES_ASSISTED/FeatureServer/0/query` |
| `multifamily_last_page.json` | same as above |
| `s202_page.json` | `BASE/HUD_Section_202_Properties/FeatureServer/0/query` |
| `lihtc_page.json` | `BASE/LIHTC/FeatureServer/0/query` |
| `pha_page.json` | `BASE/Public_Housing_Authorities/FeatureServer/0/query` |
| `public_housing_page.json` | `BASE/Public_Housing_Developments/FeatureServer/0/query` |
| `arcgis_error.json` | multifamily query with `where=NO_SUCH_FIELD=1` |
| `gazetteer_sample.txt` | `https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_zcta_national.zip` |

## Notes

- JSON files are the server response bodies, unmodified.
- `public_housing_page.json` and `pha_page.json` were recaptured separately on
  2026-12-22 by calling `capture_layer` for that one layer (the field lists
  changed); the other fixtures were not fetched again.
- Each query lists its `outFields` explicitly and mixes CA, NJ and NY records.
- `*_page.json`: `exceededTransferLimit: true` was set by the server.
- `multifamily_last_page.json` has no `exceededTransferLimit` key and shares no
  property with `multifamily_page.json`, so reading both in order gives 40
  records.
- The records are a test sample chosen by `OBJECTID`, not a contiguous page of
  the whole layer.
- `gazetteer_sample.txt`: header plus 49 tab-separated ZIP rows (including
  07302, 10001, 90012), trailing spaces stripped.
