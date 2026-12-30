# Technische Details: Tile-Server, PostGIS und CloudNativePG

Aufbau und Betrieb des Tile-Servers sowie die dafür nötigen Datenbank-Anpassungen. Die Bedienung – öffentlicher
Server, QGIS, MapLibre – steht in der [README](../README.md#tile-server-mapbox-vector-tiles).

## Adressen

| Adresse                       | Inhalt                                           |
|-------------------------------|--------------------------------------------------|
| `GET /health`                 | Healthcheck, `200 OK`                            |
| `GET /catalog`                | alle Quellen (Layer)                             |
| `GET /tiles.wind`             | TileJSON einer Quelle (Kachel-URL, Beschreibung) |
| `GET /tiles.wind/{z}/{x}/{y}` | die Kachel                                       |

Ein Layer je Energieträger: `wind`, `solar`, `biomasse`, `wasser`, `geothermie`, `stromspeicher`, `kernkraft`,
`verbrennung`, `gaserzeuger`, `gasspeicher`, `gasverbraucher`, `stromverbraucher` – jeweils als Quelle `tiles.<layer>`.
Die Kachel-URL hat keine Endung; `…/{z}/{x}/{y}.pbf` leitet mit `301` auf die endungslose URL um, ebenso ein
`/tiles/`-Präfix. Koordinaten außerhalb der Zoomstufe (`x` oder `y` ≥ 2^z) und Zoomstufen über 14 antworten mit `404`.
Die Vorschau-Karte der Web-UI ist standardmäßig aus (`web_ui: disable`), zum Testen Martin mit `--webui enable-for-all`
starten.

## PostGIS

Die Kacheln brauchen PostGIS: das Image `postgres:18` ist deshalb durch `postgis/postgis:18-3.6` ersetzt (Compose und
Helm). Das Image baut auf dem offiziellen Postgres-Image auf, das bestehende Datenverzeichnis funktioniert also weiter,
ein Dump und Restore ist nicht nötig. `CREATE EXTENSION IF NOT EXISTS postgis;` steht in `db/udf.sql`.

Statt einer gespeicherten Geometriespalte gibt es nur einen GiST-Index auf dem aus den Koordinaten berechneten Punkt
(`GeomIndices` in `db/entities.py`, angelegt in `write_constraints()` von `import_mastr.py`). Der Import bleibt damit
unverändert, zusätzlicher Plattenplatz entsteht nur für den Index (grob 50–70 Byte je Einheit mit Koordinaten).

## Funktionen statt Tabellen oder Views

Die Layer sind Function Sources aus `db/tiles.sql`: pro Energieträger eine Funktion `tiles.<traeger>(z, x, y)`, die mit
`ST_AsMVT` die Kachelbytes zurückgibt. Eine View würde den `DROP TABLE` beim Import mit `--cleanup` blockieren, eine
plpgsql-Funktion übersteht den Neuaufbau. Die Funktionen sind `SECURITY DEFINER` mit festem `search_path`; Martin
verbindet sich mit der Rolle `tiles_reader`, die nur `USAGE` auf das Schema `tiles` und `EXECUTE` auf die Funktionen
hat. Sie kann die Einheiten-Tabellen nicht lesen, und `martin/config.yaml` veröffentlicht mit `tables: false`
grundsätzlich keine Tabellen.

Martin liest den `COMMENT ON FUNCTION` als TileJSON, die Kommentare in `db/tiles.sql` sind deshalb JSON-Objekte mit
einer `description`. Neue Layer erscheinen ohne Neustart: Martin liest den Katalog alle 10 Minuten neu ein
(`reload_interval`).

Die Rolle legt `import_mastr.py` an (`create_tiles_role`, Passwort aus `TILES_DB_PASSWORD`, Standard `tiles`). Ohne
`CREATEROLE` – etwa bei einer CloudNativePG-Rolle – muss sie einmalig von einem Administrator angelegt werden, der
Import läuft dann mit einer Warnung weiter.

## Attribute und Bündelung

Jedes Feature hat `mastr_nr`, `name`, `kw`, `status` und – wo vorhanden – `park` (Windpark, Solarpark, Kraftwerk).
`kw` ist die Nettonennleistung (bei Gaserzeugern, Gas- und Stromspeichern die jeweilige Leistungsspalte des MaStR),
`status` der Betriebsstatus als Text (z. B. „In Betrieb“, „Endgültig stillgelegt“).

Dazu kommen für alle Layer `inbetriebnahme` und `stillgelegt_am` (ISO-Datum als Text), `betreiber` (Firmenname des
Anlagenbetreibers aus `Marktakteure`, bei natürlichen Personen Vor- und Nachname, per `LEFT JOIN`), `gemeinde`,
`gemeindeschluessel` und `aktualisiert_am` (Datum der letzten MaStR-Aktualisierung) sowie – in den acht
Strom-Erzeugungs- und Speichertabellen – `brutto_kw`, `fernsteuerbar_nb`, `fernsteuerbar_dv` und `hochspannung`.
Die Gas- und Verbrauchertabellen kennen diese Spalten im MaStR nicht, dort fehlen sie.

Je Energieträger zusätzlich:

| Layer              | Felder                                                                                       |
|--------------------|----------------------------------------------------------------------------------------------|
| `wind`             | `nabenhoehe`, `rotordurchmesser`, `hersteller`, `typ`, `offshore`, `buergerenergie`, `einspeisungsart`, `rotorblattenteisung`, `nachtkennzeichnung`, `auflage_leistungsbegrenzung`, `auflage_schall_nachts`, `auflage_schall_tagsueber`, `auflage_schattenwurf`, `auflage_tierschutz`, `auflage_eiswurf`, `auflage_sonstige`, `wassertiefe` |
| `solar`            | `art`, `module`, `ausrichtung`, `neigung`, `flaeche_ha`, `speicher_am_ort`, `buergerenergie`, `einspeisungsart`, `leistungsbegrenzung`, `nutzungsbereich`, `solaranlagenkategorie` |
| `biomasse`         | `brennstoff`, `biomasseart`, `technologie`, `einspeisungsart`, `netzreserve`, `kapazitaetsreserve` |
| `wasser`           | `art`, `park`, `einspeisungsart`, `netzreserve`, `kapazitaetsreserve`, `art_des_zuflusses`, `minderung_stromerzeugung`, `bestandteil_grenzkraftwerk` |
| `geothermie`       | `technologie`, `einspeisungsart`, `netzreserve`, `kapazitaetsreserve`                        |
| `stromspeicher`    | `batterietechnologie`, `acdc`, `einsatzort`, `pumpspeicher`, `notstrom`, `wechselrichter`, `einspeisungsart`, `netzreserve`, `kapazitaetsreserve`, `technologie`, `eeg_anlagentyp`, `pumpbetrieb_leistungsaufnahme` |
| `kernkraft`        | `block`, `technologie`, `einspeisungsart`, `netzreserve`, `kapazitaetsreserve`               |
| `verbrennung`      | `brennstoff`, `kombibetrieb`, `einsatzort`, `notstrom`, `block`, `einspeisungsart`, `netzreserve`, `kapazitaetsreserve`, `weiterer_hauptbrennstoff`, `technologie`, `datum_baubeginn`, `sicherheitsbereitschaft_ab` |
| `gaserzeuger`      | `technologie`                                                                                |
| `gasspeicher`      | `speicherart`, `arbeitsgasvolumen`, `ausspeicherleistung`, `brennwert`                       |
| `gasverbraucher`   | `dient_der_stromerzeugung`                                                                   |
| `stromverbraucher` | `anzahl_groesser_50mw`                                                                       |

`einspeisungsart` ist die Einspeiseart als Text (Volleinspeisung oder Teileinspeisung einschließlich Eigenverbrauch),
`netzreserve` und `kapazitaetsreserve` die Teilnahme an Netz- bzw. Kapazitätsreserve. Die sieben `auflage_*`-Felder des
Wind-Layers sind die `AuflageAbschaltung…`/`AuflagenAbschaltung…`-Spalten des MaStR. Die Flurstücksnummer bleibt
bewusst draußen: sie ist je Einheit verschieden und würde das Value-Dictionary der Kachel um rund 480 kB aufblähen –
über `mastr_nr` lässt sie sich gezielt nachschlagen.

Katalogwerte (`status`, `art`, `brennstoff`, `hersteller`, `technologie`, …) werden im Tile aufgelöst: ein `LEFT JOIN`
auf `katalogwerte` liefert den Text statt der ID, `eeg_anlagentyp` kommt aus der eigenen Tabelle `einheitentypen`.
Das MVT-Value-Dictionary speichert jedes verschiedene Label nur einmal je Kachel, deshalb hängt der Größenzuwachs an
der Zahl der verschiedenen Werte, nicht an der Zahl der Features. Unbekannte IDs bleiben `NULL`, wie im
CSV-/Parquet-Export. Die Auswahl steht in `db/tiles.sql`.

Jeder Layer bündelt seine Punkte unterhalb einer Zoomstufe je Rasterzelle (64 × 64 Zellen pro Kachel) zu einem
Feature mit `anzahl` und `kw`; darüber kommt jede Einheit einzeln. Die Grenze hängt an der Zahl der Einheiten: Solar
und Stromspeicher haben Millionen Einheiten und bündeln bis Zoom 10, die übrigen Layer haben einige zehntausend und
bündeln unterhalb von Zoom 7. `stromverbraucher` hat im MaStR keine Leistungsspalte, seine Zellen tragen nur `anzahl`.

Die gebündelten Kacheln lesen nicht die Einheiten-Tabellen, sondern `tiles.grid`: eine Zeile je ~1-km-Zelle
(0,01 Grad) und Layer mit der Zahl der Einheiten und ihrer summierten Leistung. `db/grid.sql` baut die Tabelle nach
jedem Import neu auf (`refresh_tile_grid` in `import_mastr.py`). Der Grund ist die I/O: eine z4-Kachel von Solar
aggregiert 266.000 Einheiten, und ein Scan über die 2-GB-Tabelle kostet 30 s, weil der GiST-Index die Zeilen in
zufälliger Reihenfolge von der Platte liest (203.000 Blöcke, 1,6 GB). Aus dem Grid sind es wenige tausend Zeilen.

Ohne Bündelung wäre eine z0-Kachel von `wind` 4,7 MB groß (43.000 Einheiten, gzip 1,5 MB); gebündelt sind es rund
50–100 kB. Eine z10-Kachel mit rund 10.000 Solaranlagen liegt unkomprimiert im Bereich einiger hundert KB bis etwa
1 MB. Wenn das zu langsam wird, hebt man die Grenze in `tiles.solar` und `tiles.stromspeicher` von `z < 10` auf
`z < 11` oder `z < 12`.

Filter pro Anfrage (z. B. `…/{z}/{x}/{y}?min_kw=1000`) sind mit Martin über einen vierten Parameter `query json`
möglich; die Layer hier verzichten darauf, damit die Kacheln klein bleiben.

## TileJSON

Martin liest den `COMMENT ON FUNCTION` als TileJSON. Jede Funktion liefert deshalb neben `description` auch
`minzoom`/`maxzoom` (0/14), `bounds` (Deutschland einschließlich der Offshore-Gebiete), `center`, `attribution`
(MaStR-Datenlizenz dl-de/by-2-0), `format` (`pbf`), `scheme` (`xyz`) und `vector_layers` mit den Feldnamen und
Typen (`String`, `Number`, `Boolean`). `vector_layers` ist die einzige Stelle, an der ein Client das Attributschema
findet; `tests/test_tiles_sql.py` prüft, dass die Felder mit den `AS`-Aliassen in `db/tiles.sql` übereinstimmen.

Die `tiles`-URL in der TileJSON baut Martin aus der Anfrage. Hinter einem TLS-Reverse-Proxy muss der Proxy deshalb
`X-Forwarded-Proto`, `X-Forwarded-Host` und `X-Rewrite-URL` setzen, sonst steht in der TileJSON `http://…` statt
`https://…` und Browser blockieren die Kacheln als Mixed Content. `check_tileserver.py` prüft, dass Schema und Host
der `tiles`-URL zur Basis-URL passen.

## Betrieb

In `docker-compose.yaml` läuft Martin auf `127.0.0.1:8082` (Container-Port 7800); die Konfiguration liegt in
`martin/config.yaml` und wird
schreibgeschützt nach `/etc/martin/config.yaml` gemountet. In Produktion gehört Martin hinter einen Reverse Proxy, etwa
den Apache aus `httpd-static` (`/tiles/` → `martin:7800`) oder den Ingress aus dem Helm-Chart (`martin.ingress`). CORS
ist per Default für alle Origins erlaubt.

Im Helm-Chart: `martin.enabled`, `martin.image`, `martin.containerPort`, `martin.dbPassword`, `martin.service` und
`martin.ingress`. Die Konfigurationsdatei steckt als ConfigMap im Chart (`charts/mastr-tool/files/martin.yaml`,
identisch
zu `martin/config.yaml`); Verbindungs-URL und Port kommen über `MARTIN_DATABASE_URL` und `MARTIN_LISTEN_ADDRESSES` aus
der Umgebung. Das Deployment wartet im Standalone-Modus auf die Datenbank.

Der Kachel-Cache ist auf 768 MiB und eine TTL von 24 h konfiguriert (`cache` in `martin/config.yaml`). Nach jedem Import
leert `download-mastr.sh` ihn über `DELETE /cache/{source_id}` (Endpunkt `endpoints.purge_cache`), damit die Karte
sofort die neuen Daten zeigt. Die TTL ist nur noch das Sicherheitsnetz, falls der Purge nicht durchgeht; während des
mehrstündigen Imports selbst liefert der Cache weiter die alten Kacheln, statt mit Fehlern zu antworten.

Die Adresse des Tile-Servers für den Purge kommt aus `MARTIN_URL` (Compose: `http://martin:7800`, im Chart
`http://<release>-martin:7800`). Ist sie leer oder Martin nicht erreichbar, wird nur gewarnt – der Import läuft
weiter.

Ein Memory-Limit für den Container muss über 768 MiB Luft lassen – bei `limits.memory: 768Mi` würde Martin durch den
Cache selbst in den OOM-Kill laufen. Die PMTiles-, Font- und Sprite-Caches bleiben leer, ihre Budgets werden nicht vorab
belegt.

### Version und Image

Das Image von Martin 2 braucht auf x86_64 eine CPU mit x86-64-v3 (AVX2, ab ca. 2015), sonst bricht es mit
`illegal instruction` ab. Für ältere CPUs gibt es den Tag mit der Endung `-legacycpu`. Das Image enthält keine Shell und
läuft als Benutzer 65532: Healthchecks müssen `martin health` direkt aufrufen, und `martin/config.yaml` muss für alle
lesbar sein.

Martin 2 liefert dieselben Kacheln zusätzlich unter `/ogc` als OGC API aus. Das lässt sich in der Konfiguration nicht
abschalten; wer den Zugang nicht anbieten will, sperrt den Pfad im Reverse Proxy – wie `/cache` (Purge ohne
Anmeldung) und `/_/metrics`.

Clients, die mit `Accept: application/vnd.maplibre-tile` ausdrücklich danach fragen (MapLibre mit `encoding: "mlt"`),
bekommen MLT statt MVT. `convert_to_mlt: disabled` würde diese Clients mit `406` abweisen.

## Speicherbudget (3 GiB)

Die Box hat 3 GiB RAM, und der Import ist die Speicherspitze: er läuft parallel zu Postgres, Martin und der Web-UI.
Bewusste Container-Limits gibt es nicht – der OOM-Killer des Hosts entscheidet selbst, wen er trifft, und das ist meist
der größte Verbraucher. Ein paar GB Swap auf dem Host sind die günstigere Versicherung: die Datenbank lässt sich aus
dem Dump neu aufbauen, ein OOM-Kill mitten im mehrstündigen Import kostet dagegen Stunden.

| Verbraucher                                                 | RSS         |
|-------------------------------------------------------------|-------------|
| OS + Docker                                                 | ~400 MB     |
| Postgres (256 MB `shared_buffers` + ~15 Backends)           | ~450 MB     |
| Martin (768 MB Kachel-Cache + Overhead)                     | ~850 MB     |
| mastr-app                                                   | ~150 MB     |
| mastr-static                                                | ~30 MB      |
| **Leerlauf**                                                | **~1,9 GB** |
| Import, 4 Worker (XML-Blöcke + COPY-Batches zu 1000 Zeilen) | ~400 MB     |
| `CREATE INDEX` (`maintenance_work_mem`)                     | ~260 MB     |

Damit bleiben im Peak rund 500 MB Luft. Drei Konsequenzen für Postgres:

- `shared_buffers` bleibt bei 256 MB. Der OS-Page-Cache deckt den Rest, ein größerer Wert würde dem Import den Platz
  wegnehmen.
- `max_parallel_workers_per_gather` und `max_parallel_maintenance_workers` stehen auf 0: jeder Worker bekommt eigenes
  `work_mem` und reserviert seinen Speicher in `/dev/shm`. Die Kachel-Abfragen sind Index-Scans und profitieren nicht
  davon, und `import_mastr.py` setzt `maintenance_work_mem = 256MB` – ein paralleler Index-Build würde das mit der
  Worker-Zahl multiplizieren.
- `effective_cache_size` steht auf 1536 MB (die Hälfte des RAM), nicht auf dem Default von 4 GB: sonst rechnet der
  Planer mit einem Page-Cache, den die Box nicht hat. `random_page_cost = 1.1` sagt ihm, dass die Daten auf einer SSD
  liegen – die Kachel-Abfragen sind GiST-Index-Scans mit wahlfreiem Heap-Zugriff.

Für die Rolle `tiles_reader` setzt `import_mastr.py` zusätzlich `jit = off` und `statement_timeout = '30s'`. JIT kostet
bei den kurzen Kachel-Abfragen mehr, als es bringt; das Timeout verhindert, dass eine entartete Abfrage eine der acht
Pool-Verbindungen von Martin blockiert. Beide Einstellungen hängen an der Rolle, damit der Import sein JIT für den
Grid-Neuaufbau in `db/grid.sql` behält.

## Datenbankauszug `mastr-latest.sql`

`pg_dump` schreibt die PostGIS-Extension und die GiST-Indizes mit, wer den Auszug einspielt, braucht also PostGIS.
Das Schema `tiles` ist ausgeschlossen (`--exclude-schema=tiles`): die Funktionen sind deploymentspezifisch und werden
bei jedem Import neu angelegt. `--exclude-extension` hilft nicht, weil die Indizes auf den Einheiten-Tabellen die
PostGIS-Funktionen benötigen.

## CloudNativePG

Die verwaltete Rolle `mastr` ist kein Superuser und hat kein `CREATEROLE`. Extension und Rolle müssen dort einmalig
vom Administrator angelegt werden (siehe `charts/mastr-tool/values-cnpg.yaml`):

```sql
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE ROLE tiles_reader LOGIN PASSWORD 'tiles';
```

