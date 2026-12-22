-- ============================================================================
-- Migration: 0071_alpr_new_identifiers_2026_12.sql
-- Slot:      0071 (scripts/next_migration_slot.py at write time).
-- Origin:    ALPR source run, 2026-12-18. 79 candidates reviewed; these 14 kept.
--
-- Adds 14 identifiers, each with one linked raw_observations row:
--    2 ble_service   Axon camera service UUIDs, read out of Axon's own apps
--    1 ssid_pattern  Axon Outpost setup Wi-Fi name (held out of the feeds by
--                    the `axon-` entry in _SSID_PATTERN_FP_HOLD_STEMS)
--   11 alpr_model    model numbers: Axon, Motorola, Vigilant, ELSAG, GeoVision,
--                    Kapsch
--
-- Confidence sits inside each source_type band of METHODOLOGY section 5.1. All
-- 14 rest on one source each, so none gets the corroboration boost.
-- source_sha256 in notes is the hash of the saved copy the value was read from.
--
-- No DDL; schema_version stays 35. Re-apply fails closed (pre-state counts, and
-- none of the 14 may already be present).
-- ============================================================================

.bail on

PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

CREATE TEMP TABLE _m71_pre AS SELECT
    (SELECT COUNT(*) FROM identifiers WHERE superseded_by IS NULL) AS active,
    (SELECT COUNT(*) FROM identifiers)                             AS total,
    (SELECT MAX(id) FROM identifiers)                              AS max_id,
    (SELECT COUNT(*) FROM raw_observations)                        AS raw_total,
    (SELECT MAX(version) FROM schema_version)                      AS sv_max;

CREATE TEMP TABLE _m71_c (
    identifier TEXT NOT NULL, identifier_type TEXT NOT NULL, device_category TEXT NOT NULL,
    manufacturer TEXT NOT NULL, confidence INTEGER NOT NULL, source_url TEXT NOT NULL,
    source_type TEXT NOT NULL, geographic_scope TEXT NOT NULL, source_excerpt TEXT NOT NULL,
    source_sha256 TEXT NOT NULL, basis TEXT NOT NULL,
    PRIMARY KEY (identifier, identifier_type));
INSERT INTO _m71_c VALUES
    ('9ec5d2b8-8f51-4dea-9cd3-f3dea220b5e0', 'ble_service', 'body_cam', 'Axon', 87, 'APK extract: com.evidence.flex@6.1.3.apk SHA-256 08e3efdf1d2261a9239c4c7375fbc60cb7ad1d6ffa07f6774b8b3f9e539b17a5', 'manufacturer_app', 'global', 'AmbaCameraScanner.ADM_SERVICE_UUID = 9ec5d2b8-8f51-4dea-9cd3-f3dea220b5e0', '08e3efdf1d2261a9239c4c7375fbc60cb7ad1d6ffa07f6774b8b3f9e539b17a5', 'Service UUID the app''s camera scanner puts in its BLE ScanFilter.'),
    ('5245534f-4c56-4142-4c45-43414d465631', 'ble_service', 'body_cam', 'Axon', 87, 'APK extract: com.axon.one 3.2.0 xapk SHA-256 800619a72f2166b1028de4d686f91c2028a94ffacad3df6735f834e145c19123', 'manufacturer_app', 'global', 'UUID.fromString("5245534f-4c56-4142-4c45-43414d465631")', '680b427b1dbcac4e21302ca4bec36e1c7f79cca041533034c519f593827e5f3c', 'Service UUID the app puts in its BLE ScanFilter, with service data. The bytes are ASCII RESOLVABLECAMFV1.'),
    ('BCAV1F2-C600', 'alpr_model', 'alpr', 'Motorola Solutions', 85, 'https://www.cisa.gov/news-events/ics-advisories/icsa-24-165-19', 'regulatory', 'global', '"name": "Vigilant Fixed LPR Coms Box (BCAV1F2-C600)"', '58493538059f010b545e1d6ed861a045de07ecef7e3621b959c9ca0b811a8b6e', 'Vigilant Fixed LPR Coms Box, named in CISA advisory ICSA-24-165-19.'),
    ('AX1031', 'alpr_model', 'alpr', 'Axon', 80, 'https://web.archive.org/web/2025/https://cdn.mediavalet.com/usva/axon/DEnxK4UE1Ey26ilyGJfvhw/f4J6jBjgQU2ZzJMLU7dBCQ/Original/Axon%20Fleet%203%20User%20Guide%20EN_US.pdf', 'manufacturer_doc', 'global', 'For Fleet Dual-View camera model AX1031 and Fleet interior camera mode AX1032.', '0b8d826b1417895d2aecbe6228b7445ec087f61311854e3357f8abd128352e1b', 'Axon Fleet 3 dual-view in-car camera.'),
    ('GV-LPC2011', 'alpr_model', 'alpr', 'GeoVision', 75, 'https://talosintelligence.com/vulnerability_reports/TALOS-2026-2329', 'academic', 'global', 'https://www.geovision.com.tw/product/GV-LPC2011', 'c8e4d4420292a2473863a9fbe02930f7e3e5464718b49822227445bb628cd120', 'Plate-reading camera named in Cisco Talos report TALOS-2026-2329.'),
    ('LPC2211', 'alpr_model', 'alpr', 'GeoVision', 75, 'https://talosintelligence.com/vulnerability_reports/TALOS-2026-2329', 'academic', 'global', 'GeoVision LPC2011/LPC2211 Web Interface privilege escalation vulnerability', 'c8e4d4420292a2473863a9fbe02930f7e3e5464718b49822227445bb628cd120', 'Plate-reading camera named in Cisco Talos report TALOS-2026-2329.'),
    ('AX1054', 'alpr_model', 'alpr', 'Axon', 80, 'https://cdn.mediavalet.com/usva/axon/Jzw3zRJc7EW1Px37-blUsg/HAb27RrSpk-wvTKxFeXWAw/Original/Axon%20Outpost%20User%20Guide%20EN_US.pdf', 'manufacturer_doc', 'global', 'Models: AX1054', '5487c3e08514df9b9ff61bfc2c6a22d97c23cf5c5ce4a09350ad97763498a203', 'Axon Outpost, fixed ALPR camera.'),
    ('MPH-900', 'alpr_model', 'alpr', 'ELSAG', 75, 'https://assets.aclu.org/live/uploads/document/alprpra_evanstonpd_evanstonil.PDF', 'foia', 'US', 'MPH-900 is a trademark of ELSAG North America, LLC', '2e3bf7ac86dd76da7568285f83f5010c1ed0fac4c583a64882ee94e7cb5d16e2', 'ELSAG North America plate reader, in Evanston Police records released by the ACLU.'),
    ('VSF-050-L5F', 'alpr_model', 'alpr', 'Vigilant Solutions', 75, 'https://agendas.addisontx.gov/docs/2021/CM/20210427_6800/3870%5FLPR%20Project%20Quotation%2Epdf', 'procurement', 'US', 'VSF-050-L5F L5F Fixed LPR Camera with Sun Shield - 50mm Lens with Camera Cable', 'c150ff52d076e7107d7bdd96df3f99da97db3cdd1953551f5aab671b942d2d73', 'Line item in a 2021 quotation to Addison, Texas.'),
    ('VSF-L5Q-S-KIT', 'alpr_model', 'alpr', 'Vigilant Solutions', 75, 'https://agendas.addisontx.gov/docs/2021/CM/20210427_6800/3870%5FLPR%20Project%20Quotation%2Epdf', 'procurement', 'US', 'VSF-L5Q-S-KIT L5Q Quick Deploy LPR Camera System', 'c150ff52d076e7107d7bdd96df3f99da97db3cdd1953551f5aab671b942d2d73', 'Line item in a 2021 quotation to Addison, Texas.'),
    ('VSF-025-RHD', 'alpr_model', 'alpr', 'Vigilant Solutions', 75, 'https://agendas.addisontx.gov/docs/2021/CM/20210427_6800/3870%5FLPR%20Project%20Quotation%2Epdf', 'procurement', 'US', 'VSF-025-RHD Vigilant Fixed LPR ReaperHD Camera with Sun Shield - 25mm Lens with Camera', 'c150ff52d076e7107d7bdd96df3f99da97db3cdd1953551f5aab671b942d2d73', 'Line item in a 2021 quotation to Addison, Texas.'),
    ('CDM-3-344-L5M', 'alpr_model', 'alpr', 'Vigilant Solutions', 75, 'https://cdn.muckrock.com/inbound_request_attachments/CityOfCalumet/177086/Calumet_City_PD_-_2_3_Cam_L5Ms.pdf', 'procurement', 'US', 'CDM-3-344-L5M Hardware:', '1d0e0ea66a114da3b322e4256b58ff7efd33207cfd634a7aa4bcc74155213f18', 'Line item in a quotation to Calumet City Police, released on MuckRock.'),
    ('VRX-3550', 'alpr_model', 'alpr', 'Kapsch TrafficCom', 80, 'https://kapsch.net/_Resources/Persistent/6ae7f9e2977bd586bc242cb04f4b402036f55291/Kapsch_VRX-3550_Datasheet_EN.pdf', 'manufacturer_doc', 'global', 'ANPR/LPR camera for MLFF tolling and enforcement', 'bcad90045278110e777734d284fcd25a44da56c82b1589c9e650a1b2ccdb5dc1', 'ANPR camera for tolling and enforcement, from the maker''s datasheet.'),
    ('(?i)^AXON-[0-9A-Z]{9}$', 'ssid_pattern', 'alpr', 'Axon', 75, 'https://cdn.mediavalet.com/usva/axon/PDXPKtjzPEu_TrYeU47ySA/UrbDMy0i5UOPHraOAmnJAw/Original/Axon%20Outpost%20Mobile%20App%20Guide%20EN_US.pdf', 'manufacturer_doc', 'global', 'The Wi-Fi network "AXON-D20A05820" does not appear to be connected to the internet', '9a1fc5b8004df72278100af2df15cdc197b4b38bd9dd9f5902eebdcb6dec3cd5', 'Wi-Fi network an Axon Outpost camera offers during setup; the guide says it disconnects after install. Built from one sample, AXON-D20A05820: the length of 9 is inferred. Held out of the scanner feeds because the substring axon- also matches names such as Jaxon-WiFi.');

-- ---- preconditions (each a CHECK so it reports; the _go gate enforces) -----
CREATE TEMP TABLE _m71_p1 (ok INTEGER CHECK (ok = 1));  -- pre-state
INSERT INTO _m71_p1(ok) SELECT CASE WHEN active = 45773 AND total = 46613
    AND max_id = 47431 AND sv_max = 35 THEN 1 ELSE 0 END FROM _m71_pre;

CREATE TEMP TABLE _m71_p2 (ok INTEGER CHECK (ok = 1));  -- the set has its stated shape
INSERT INTO _m71_p2(ok) SELECT CASE WHEN COUNT(*) = 14
    AND SUM(identifier_type = 'ble_service') = 2
    AND SUM(identifier_type = 'ssid_pattern') = 1
    AND SUM(identifier_type = 'alpr_model') = 11 THEN 1 ELSE 0 END FROM _m71_c;

CREATE TEMP TABLE _m71_p3 (ok INTEGER CHECK (ok = 1));  -- none present, any type or case
INSERT INTO _m71_p3(ok) SELECT CASE WHEN (SELECT COUNT(*) FROM identifiers
    WHERE lower(identifier) IN (SELECT lower(identifier) FROM _m71_c)) = 0
  THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m71_go AS SELECT 1 AS ok WHERE
       (SELECT COUNT(*) FROM _m71_p1) = 1 AND (SELECT ok FROM _m71_p1) = 1
   AND (SELECT COUNT(*) FROM _m71_p2) = 1 AND (SELECT ok FROM _m71_p2) = 1
   AND (SELECT COUNT(*) FROM _m71_p3) = 1 AND (SELECT ok FROM _m71_p3) = 1;

-- ==== 1. the identifiers ====================================================
INSERT INTO identifiers (identifier, identifier_type, device_category, manufacturer,
    confidence, source_url, source_type, geographic_scope, source_excerpt, notes,
    first_seen, last_verified)
SELECT identifier, identifier_type, device_category, manufacturer, confidence,
       source_url, source_type, geographic_scope, source_excerpt,
       json_object('migration', '0071', 'cohort', 'alpr_new_ids_2026_12', 'basis', basis,
                   'source_sha256', source_sha256),
       '2026-12-18T00:00:00Z', '2026-12-21T00:00:00Z'
  FROM _m71_c
 WHERE (SELECT COUNT(*) FROM _m71_go) = 1
 ORDER BY identifier_type, identifier;

-- ==== 2. one raw observation behind each ====================================
INSERT INTO raw_observations (source_url, raw_payload, candidate_identifier, candidate_type,
    candidate_category, candidate_manufacturer, source_excerpt, captured_at, processed_at,
    promoted_identifier_id, notes)
SELECT c.source_url, json_object('source_sha256', c.source_sha256), c.identifier,
       c.identifier_type, c.device_category, c.manufacturer, c.source_excerpt,
       '2026-12-18T00:00:00Z', '2026-12-21T00:00:00Z', i.id,
       json_object('migration', '0071', 'cohort', 'alpr_new_ids_2026_12')
  FROM _m71_c c
  JOIN identifiers i ON i.identifier = c.identifier AND i.identifier_type = c.identifier_type
 WHERE i.id > (SELECT max_id FROM _m71_pre)
   AND (SELECT COUNT(*) FROM _m71_go) = 1
 ORDER BY i.id;

-- ---- post-conditions ------------------------------------------------------
CREATE TEMP TABLE _m71_post (ok INTEGER CHECK (ok = 1));
INSERT INTO _m71_post(ok) SELECT CASE WHEN (
       (SELECT COUNT(*) FROM identifiers WHERE superseded_by IS NULL)
         = (SELECT active FROM _m71_pre) + 14
   AND (SELECT COUNT(*) FROM identifiers) = (SELECT total FROM _m71_pre) + 14
   AND (SELECT COUNT(*) FROM raw_observations) = (SELECT raw_total FROM _m71_pre) + 14
   AND (SELECT COUNT(DISTINCT promoted_identifier_id) FROM raw_observations
         WHERE promoted_identifier_id > (SELECT max_id FROM _m71_pre)) = 14
) THEN 1 ELSE 0 END;

DROP TABLE _m71_pre;
DROP TABLE _m71_c;
DROP TABLE _m71_p1;
DROP TABLE _m71_p2;
DROP TABLE _m71_p3;
DROP TABLE _m71_go;
DROP TABLE _m71_post;

COMMIT;
