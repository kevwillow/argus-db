-- ============================================================================
-- Migration: 0068_review_2026_12_withdrawals_and_path_scrub.sql
-- Slot:      0068 (scripts/next_migration_slot.py at write time).
-- Origin:    outside code reviews of v2.0.0, 2026-12-12; scope approved by the
--            maintainer the same day.
--
-- Three data fixes, one transaction, every write gated on every precondition.
--
-- 1. Withdraw three ALPR OUI rows landed by 0066. The IEEE MA-L assignees are
--    not the ALPR vendors the rows name:
--      00:0a:b1  GENETEC Corporation, Shinjuku-ku, Tokyo, JP  (Genetec Inc. is
--                in Montreal; a different company)
--      00:c0:c9  ELSAG BAILEY PROCESS AUTOMATION, Wickliffe, OH, US (industrial
--                process control)
--      00:40:de  Elsag Datamat spa, Genova, IT (a conglomerate; its OUI covers
--                far more than ALPR, so it fails the multi-vendor bar)
--    CP32 §9 self-loop withdrawal (superseded_by = id), confidence 0, reason
--    recorded in notes.withdraw_audit.
--
-- 2. Withdraw three behavioral signatures that name Rayhunter-supported
--    DETECTOR modems as imsi_catcher (ids 163, 164, 165). Operator-side hardware
--    must never be a detection target (README, operator-stack self-exclusion).
--    behavioral_signatures has no superseded_by column, so the row is set to
--    device_category 'unknown', which the exporter already drops
--    (unknown_category bin), and the reason goes in notes.withdraw_audit. No DDL.
--
-- 3. Remove notes.local_artifact_path from the 38 rows (0059, lane W) whose
--    value is a maintainer-local filesystem path. fetched_sha256 and
--    source_url still carry the provenance. Exact text removal, so the rest of
--    each notes document is byte-identical.
--
-- No DDL; schema_version stays 35. Re-apply fails closed (pre-state counts).
-- ============================================================================

.bail on

PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

CREATE TEMP TABLE _m68_pre AS SELECT
    (SELECT COUNT(*) FROM identifiers WHERE superseded_by IS NULL) AS active,
    (SELECT COUNT(*) FROM identifiers)                             AS total,
    (SELECT MAX(version) FROM schema_version)                      AS sv_max,
    (SELECT COUNT(*) FROM behavioral_signatures)                   AS bs_total,
    (SELECT COUNT(*) FROM behavioral_signatures
      WHERE device_category = 'unknown')                           AS bs_unknown,
    (SELECT COUNT(*) FROM identifiers
      WHERE notes LIKE '%"local_artifact_path":"/home/%')          AS path_rows;

CREATE TEMP TABLE _m68_path_ids AS
  SELECT id FROM identifiers WHERE notes LIKE '%"local_artifact_path":"/home/%';

-- ---- preconditions (each a CHECK so it reports; the _go gate enforces) -----
CREATE TEMP TABLE _m68_p1 (ok INTEGER CHECK (ok = 1));  -- pre-state
INSERT INTO _m68_p1(ok) SELECT CASE WHEN (
       (SELECT active FROM _m68_pre) = 45809
   AND (SELECT total FROM _m68_pre) = 46613
   AND (SELECT sv_max FROM _m68_pre) = 35
   AND (SELECT bs_total FROM _m68_pre) = 214
   AND (SELECT bs_unknown FROM _m68_pre) = 6
   AND (SELECT path_rows FROM _m68_pre) = 38) THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m68_p2 (ok INTEGER CHECK (ok = 1));  -- the 3 OUI rows, active
INSERT INTO _m68_p2(ok) SELECT CASE WHEN (SELECT COUNT(*) FROM identifiers
    WHERE superseded_by IS NULL AND identifier_type = 'oui' AND device_category = 'alpr'
      AND ((id = 44828 AND identifier = '00:0a:b1')
        OR (id = 44829 AND identifier = '00:40:de')
        OR (id = 44830 AND identifier = '00:c0:c9'))) = 3 THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m68_p3 (ok INTEGER CHECK (ok = 1));  -- the 3 Rayhunter rows
INSERT INTO _m68_p3(ok) SELECT CASE WHEN (SELECT COUNT(*) FROM behavioral_signatures
    WHERE id IN (163, 164, 165) AND device_category = 'imsi_catcher'
      AND signature_name LIKE '%Rayhunter-supported detector%') = 3 THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m68_p4 (ok INTEGER CHECK (ok = 1));  -- path rows: one key, valid JSON
INSERT INTO _m68_p4(ok) SELECT CASE WHEN (SELECT COUNT(*) FROM identifiers
    WHERE notes LIKE '%"local_artifact_path":"/home/%'
      AND json_valid(notes)
      AND json_extract(notes, '$.local_artifact_path') LIKE '/home/%'
      AND instr(notes, '"local_artifact_path":"'
                || json_extract(notes, '$.local_artifact_path') || '",') > 0) = 38
  THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m68_go AS SELECT 1 AS ok WHERE
       (SELECT active FROM _m68_pre) = 45809
   AND (SELECT total FROM _m68_pre) = 46613
   AND (SELECT sv_max FROM _m68_pre) = 35
   AND (SELECT bs_total FROM _m68_pre) = 214
   AND (SELECT bs_unknown FROM _m68_pre) = 6
   AND (SELECT path_rows FROM _m68_pre) = 38
   AND (SELECT COUNT(*) FROM _m68_p2) = 1 AND (SELECT ok FROM _m68_p2) = 1
   AND (SELECT COUNT(*) FROM _m68_p3) = 1 AND (SELECT ok FROM _m68_p3) = 1
   AND (SELECT COUNT(*) FROM _m68_p4) = 1 AND (SELECT ok FROM _m68_p4) = 1;

-- ==== 1. withdraw the three OUI rows ========================================
UPDATE identifiers
   SET superseded_by = id,
       confidence = 0,
       notes = json_set(CASE WHEN json_valid(notes) THEN notes ELSE '{}' END,
               '$.withdraw_audit', json_object(
                 'migration', '0068',
                 'at_utc', '2026-12-12T00:00:00Z',
                 'reason', CASE identifier
                   WHEN '00:0a:b1' THEN 'IEEE MA-L assignee is GENETEC Corporation, Tokyo JP, not Genetec Inc. (Montreal); not an ALPR vendor OUI'
                   WHEN '00:c0:c9' THEN 'IEEE MA-L assignee is ELSAG BAILEY PROCESS AUTOMATION, Wickliffe OH US (industrial process control); not an ALPR vendor OUI'
                   ELSE 'IEEE MA-L assignee is Elsag Datamat spa, Genova IT, a conglomerate whose OUI covers far more than ALPR; fails the multi-vendor bar'
                 END))
 WHERE id IN (44828, 44829, 44830)
   AND identifier_type = 'oui'
   AND superseded_by IS NULL
   AND (SELECT COUNT(*) FROM _m68_go) = 1;

-- ==== 2. withdraw the three Rayhunter detector signatures ===================
UPDATE behavioral_signatures
   SET device_category = 'unknown',
       notes = json_set(CASE WHEN json_valid(notes) THEN notes ELSE '{}' END,
               '$.withdraw_audit', json_object(
                 'migration', '0068',
                 'at_utc', '2026-12-12T00:00:00Z',
                 'previous_device_category', 'imsi_catcher',
                 'reason', 'Rayhunter-supported modem: operator-side detector hardware, never a detection target (operator-stack self-exclusion)')),
       updated_at = '2026-12-12T00:00:00Z'
 WHERE id IN (163, 164, 165)
   AND device_category = 'imsi_catcher'
   AND (SELECT COUNT(*) FROM _m68_go) = 1;

-- ==== 3. remove the maintainer-local path key ===============================
UPDATE identifiers
   SET notes = replace(notes,
         '"local_artifact_path":"' || json_extract(notes, '$.local_artifact_path') || '",',
         '')
 WHERE notes LIKE '%"local_artifact_path":"/home/%'
   AND json_valid(notes)
   AND (SELECT COUNT(*) FROM _m68_go) = 1;

-- ---- post-conditions ------------------------------------------------------
CREATE TEMP TABLE _m68_post (ok INTEGER CHECK (ok = 1));
INSERT INTO _m68_post(ok) SELECT CASE WHEN (
       (SELECT COUNT(*) FROM identifiers WHERE superseded_by IS NULL)
         = (SELECT active FROM _m68_pre) - 3
   AND (SELECT COUNT(*) FROM identifiers) = (SELECT total FROM _m68_pre)
   AND (SELECT COUNT(*) FROM identifiers
         WHERE id IN (44828, 44829, 44830) AND superseded_by = id AND confidence = 0
           AND json_extract(notes, '$.withdraw_audit.migration') = '0068') = 3
   AND (SELECT COUNT(*) FROM behavioral_signatures WHERE device_category = 'unknown')
         = (SELECT bs_unknown FROM _m68_pre) + 3
   AND (SELECT COUNT(*) FROM behavioral_signatures
         WHERE id IN (163, 164, 165)
           AND json_extract(notes, '$.withdraw_audit.migration') = '0068') = 3
   AND (SELECT COUNT(*) FROM identifiers WHERE notes LIKE '%/home/%') = 0
   AND (SELECT COUNT(*) FROM identifiers
         WHERE notes LIKE '%local_artifact_path%') = 0
   AND (SELECT COUNT(*) FROM identifiers
         WHERE id IN (SELECT id FROM _m68_path_ids) AND json_valid(notes)) = 38
) THEN 1 ELSE 0 END;

DROP TABLE _m68_pre;
DROP TABLE _m68_path_ids;
DROP TABLE _m68_p1;
DROP TABLE _m68_p2;
DROP TABLE _m68_p3;
DROP TABLE _m68_p4;
DROP TABLE _m68_go;
DROP TABLE _m68_post;

COMMIT;
