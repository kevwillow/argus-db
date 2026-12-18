-- ============================================================================
-- Migration: 0070_axon_family_links_and_fcc_grantee_misattribution.sql
-- Slot:      0070 (scripts/next_migration_slot.py at write time).
-- Origin:    Axon coverage lane, extraction_outputs/axon_lane/findings.json
--            (2026-09-15, record only). Re-measured against the canonical DB
--            2026-12-17.
--
-- Two data fixes, one transaction, every write gated on every precondition.
--
-- 1. Link Axon's 2024 acquisitions to their parent. Dedrone (id 33) and
--    Fusus (id 412) get parent_manufacturer_id = 15 (Axon). Both stay
--    is_arm = 0 and query_default = 'visible', the shape 0041 used for
--    Amcrest and Lorex under Dahua: a visible brand with an owner link, not a
--    hidden arm. No search path reads parent_manufacturer_id today, so this
--    records ownership only; it does not change CLI, GUI or export output.
--
-- 2. Withdraw 33 identifier rows (ids 37105 to 37137) attributed to Axon from
--    a substring sweep of fccid.io for "axon". The grantee codes belong to
--    other companies, per the registry's own fcc_grantees table (FCC open
--    data):
--      AWW  Maxon Telecom Ltd., Seoul KR          31 rows (30 equipment_class_code,
--                                                  1 fcc_grantee_code)
--      DGN  Shaxon Industries Company, Rockville MD US   2 rows (1 + 1)
--    Axon's own grantee code is X4G ("Axon Enterprise, Inc"); its rows are
--    untouched. CP32 §9 self-loop withdrawal (superseded_by = id),
--    confidence 0, reason in notes.withdraw_audit. No row pairs to them or
--    is superseded by them, and their notes are valid JSON (all checked).
--
-- No DDL; schema_version stays 35. Re-apply fails closed (pre-state counts).
-- ============================================================================

.bail on

PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

CREATE TEMP TABLE _m70_pre AS SELECT
    (SELECT COUNT(*) FROM identifiers WHERE superseded_by IS NULL) AS active,
    (SELECT COUNT(*) FROM identifiers)                             AS total,
    (SELECT MAX(version) FROM schema_version)                      AS sv_max;

-- ---- preconditions (each a CHECK so it reports; the _go gate enforces) -----
CREATE TEMP TABLE _m70_p1 (ok INTEGER CHECK (ok = 1));  -- pre-state
INSERT INTO _m70_p1(ok) SELECT CASE WHEN (
       (SELECT active FROM _m70_pre) = 45806
   AND (SELECT total FROM _m70_pre) = 46613
   AND (SELECT sv_max FROM _m70_pre) = 35) THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m70_p2 (ok INTEGER CHECK (ok = 1));  -- hub and the two brands
INSERT INTO _m70_p2(ok) SELECT CASE WHEN (SELECT COUNT(*) FROM manufacturers
    WHERE ((id = 15 AND canonical_name = 'Axon')
        OR (id = 33 AND canonical_name = 'Dedrone')
        OR (id = 412 AND canonical_name = 'Fusus'))
      AND parent_manufacturer_id IS NULL
      AND is_arm = 0
      AND query_default = 'visible') = 3 THEN 1 ELSE 0 END;

-- The 33 rows, exact shape, with the per-grantee, per-type split the header
-- states, and notes that are valid JSON (so json_set keeps them intact).
CREATE TEMP TABLE _m70_rows AS SELECT id, identifier, identifier_type FROM identifiers
    WHERE id BETWEEN 37105 AND 37137
      AND superseded_by IS NULL
      AND manufacturer = 'Axon'
      AND confidence = 75
      AND source_type = 'crowdsourced'
      AND json_valid(notes)
      AND identifier_type IN ('equipment_class_code', 'fcc_grantee_code')
      AND ((source_url = 'https://fccid.io/AWW' AND identifier LIKE 'AWW%')
        OR (source_url = 'https://fccid.io/DGN' AND identifier LIKE 'DGN%'));

CREATE TEMP TABLE _m70_p3 (ok INTEGER CHECK (ok = 1));
INSERT INTO _m70_p3(ok) SELECT CASE WHEN (
       (SELECT COUNT(*) FROM _m70_rows) = 33
   AND (SELECT COUNT(*) FROM _m70_rows WHERE identifier LIKE 'AWW%'
         AND identifier_type = 'equipment_class_code') = 30
   AND (SELECT COUNT(*) FROM _m70_rows WHERE identifier LIKE 'AWW%'
         AND identifier_type = 'fcc_grantee_code') = 1
   AND (SELECT COUNT(*) FROM _m70_rows WHERE identifier LIKE 'DGN%'
         AND identifier_type = 'equipment_class_code') = 1
   AND (SELECT COUNT(*) FROM _m70_rows WHERE identifier LIKE 'DGN%'
         AND identifier_type = 'fcc_grantee_code') = 1) THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m70_p4 (ok INTEGER CHECK (ok = 1));  -- grantee owners as cited
INSERT INTO _m70_p4(ok) SELECT CASE WHEN (
       (SELECT COUNT(*) FROM fcc_grantees WHERE grantee_code = 'AWW') = 1
   AND (SELECT COUNT(*) FROM fcc_grantees WHERE grantee_code = 'DGN') = 1
   AND EXISTS (SELECT 1 FROM fcc_grantees
                WHERE grantee_code = 'AWW' AND grantee_name = 'Maxon Telecom Ltd.')
   AND EXISTS (SELECT 1 FROM fcc_grantees
                WHERE grantee_code = 'DGN' AND grantee_name = 'Shaxon Industries Company'))
  THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m70_p5 (ok INTEGER CHECK (ok = 1));  -- nothing pairs or chains to them
INSERT INTO _m70_p5(ok) SELECT CASE WHEN (SELECT COUNT(*) FROM identifiers
    WHERE paired_identifier_id BETWEEN 37105 AND 37137
       OR (superseded_by BETWEEN 37105 AND 37137 AND superseded_by <> id)) = 0
  THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m70_go AS SELECT 1 AS ok WHERE
       (SELECT active FROM _m70_pre) = 45806
   AND (SELECT total FROM _m70_pre) = 46613
   AND (SELECT sv_max FROM _m70_pre) = 35
   AND (SELECT COUNT(*) FROM _m70_p2) = 1 AND (SELECT ok FROM _m70_p2) = 1
   AND (SELECT COUNT(*) FROM _m70_p3) = 1 AND (SELECT ok FROM _m70_p3) = 1
   AND (SELECT COUNT(*) FROM _m70_p4) = 1 AND (SELECT ok FROM _m70_p4) = 1
   AND (SELECT COUNT(*) FROM _m70_p5) = 1 AND (SELECT ok FROM _m70_p5) = 1;

-- ==== 1. link Dedrone and Fusus to Axon =====================================
UPDATE manufacturers
   SET parent_manufacturer_id = 15
 WHERE id IN (33, 412)
   AND parent_manufacturer_id IS NULL
   AND (SELECT COUNT(*) FROM _m70_go) = 1;

-- ==== 2. withdraw the 33 misattributed fccid.io rows ========================
UPDATE identifiers
   SET superseded_by = id,
       confidence = 0,
       notes = json_set(CASE WHEN json_valid(notes) THEN notes ELSE '{}' END,
               '$.withdraw_audit', json_object(
                 'migration', '0070',
                 'at_utc', '2026-12-17T00:00:00Z',
                 'reason', CASE substr(identifier, 1, 3)
                   WHEN 'AWW' THEN 'FCC grantee AWW is Maxon Telecom Ltd., Seoul KR (fcc_grantees), not Axon; matched by a substring sweep of fccid.io for axon'
                   ELSE 'FCC grantee DGN is Shaxon Industries Company, Rockville MD US (fcc_grantees), not Axon; matched by a substring sweep of fccid.io for axon'
                 END))
 WHERE id IN (SELECT id FROM _m70_rows)
   AND superseded_by IS NULL
   AND (SELECT COUNT(*) FROM _m70_go) = 1;

-- ---- post-conditions ------------------------------------------------------
CREATE TEMP TABLE _m70_post (ok INTEGER CHECK (ok = 1));
INSERT INTO _m70_post(ok) SELECT CASE WHEN (
       (SELECT COUNT(*) FROM identifiers WHERE superseded_by IS NULL)
         = (SELECT active FROM _m70_pre) - 33
   AND (SELECT COUNT(*) FROM identifiers) = (SELECT total FROM _m70_pre)
   AND (SELECT COUNT(*) FROM identifiers
         WHERE id BETWEEN 37105 AND 37137 AND superseded_by = id AND confidence = 0
           AND json_extract(notes, '$.withdraw_audit.migration') = '0070') = 33
   AND (SELECT COUNT(*) FROM manufacturers
         WHERE id IN (33, 412) AND parent_manufacturer_id = 15
           AND is_arm = 0 AND query_default = 'visible') = 2
) THEN 1 ELSE 0 END;

DROP TABLE _m70_pre;
DROP TABLE _m70_rows;
DROP TABLE _m70_p1;
DROP TABLE _m70_p2;
DROP TABLE _m70_p3;
DROP TABLE _m70_p4;
DROP TABLE _m70_p5;
DROP TABLE _m70_go;
DROP TABLE _m70_post;

COMMIT;
