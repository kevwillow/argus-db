-- ============================================================================
-- Migration: 0069_review_2026_12_rayhunter_modem_usb_ids.sql
-- Slot:      0069 (scripts/next_migration_slot.py at write time).
-- Origin:    second outside code review of main c5c6117, 2026-12-12. Same class
--            as 0068 item 2, which the maintainer approved the same day.
--
-- Withdraw five behavioral signatures that are the USB vendor:product ids of
-- the modems Rayhunter itself runs on, labelled imsi_catcher (ids 158-162):
--   158  0x05c6:0xf601  Orbic / Kajeet RC400L
--   159  0x05c6:0xf626  Orbic / Kajeet RC400L (alternate USB mode)
--   160  0x05c6:0xf622  Orbic / Kajeet RC400L (alternate USB mode)
--   161  0x05c6:0x90b6  FY UZ801
--   162  0x2C7C:0x0125  Quectel modem (PinePhone / PinePhone Pro)
-- Operator-side hardware must never be a detection target (README,
-- operator-stack self-exclusion). behavioral_signatures has no superseded_by
-- column, so, as in 0068, the row is set to device_category 'unknown', which
-- the exporter drops (unknown_category bin), and the reason goes in
-- notes.withdraw_audit. export_behavioral_signatures.py now halts if such a
-- signature would ship.
--
-- No DDL; schema_version stays 35. Re-apply fails closed (pre-state counts).
-- ============================================================================

.bail on

PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

CREATE TEMP TABLE _m69_pre AS SELECT
    (SELECT COUNT(*) FROM identifiers WHERE superseded_by IS NULL) AS active,
    (SELECT MAX(version) FROM schema_version)                      AS sv_max,
    (SELECT COUNT(*) FROM behavioral_signatures)                   AS bs_total,
    (SELECT COUNT(*) FROM behavioral_signatures
      WHERE device_category = 'unknown')                           AS bs_unknown;

-- ---- preconditions (each a CHECK so it reports; the _go gate enforces) -----
CREATE TEMP TABLE _m69_p1 (ok INTEGER CHECK (ok = 1));  -- pre-state
INSERT INTO _m69_p1(ok) SELECT CASE WHEN (
       (SELECT active FROM _m69_pre) = 45806
   AND (SELECT sv_max FROM _m69_pre) = 35
   AND (SELECT bs_total FROM _m69_pre) = 214
   AND (SELECT bs_unknown FROM _m69_pre) = 9) THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m69_p2 (ok INTEGER CHECK (ok = 1));  -- the 5 rows, as expected
INSERT INTO _m69_p2(ok) SELECT CASE WHEN (SELECT COUNT(*) FROM behavioral_signatures
    WHERE device_category = 'imsi_catcher' AND json_valid(notes)
      AND ((id = 158 AND signature_name = '0x05c6:0xf601')
        OR (id = 159 AND signature_name = '0x05c6:0xf626')
        OR (id = 160 AND signature_name = '0x05c6:0xf622')
        OR (id = 161 AND signature_name = '0x05c6:0x90b6')
        OR (id = 162 AND signature_name = '0x2C7C:0x0125'))) = 5 THEN 1 ELSE 0 END;

CREATE TEMP TABLE _m69_go AS SELECT 1 AS ok WHERE
       (SELECT active FROM _m69_pre) = 45806
   AND (SELECT sv_max FROM _m69_pre) = 35
   AND (SELECT bs_total FROM _m69_pre) = 214
   AND (SELECT bs_unknown FROM _m69_pre) = 9
   AND (SELECT COUNT(*) FROM _m69_p2) = 1 AND (SELECT ok FROM _m69_p2) = 1;

-- ==== withdraw the five Rayhunter modem USB ids =============================
UPDATE behavioral_signatures
   SET device_category = 'unknown',
       notes = json_set(notes,
               '$.withdraw_audit', json_object(
                 'migration', '0069',
                 'at_utc', '2026-12-12T00:00:00Z',
                 'previous_device_category', 'imsi_catcher',
                 'reason', 'USB id of a Rayhunter-supported modem: operator-side detector hardware, never a detection target (operator-stack self-exclusion)')),
       updated_at = '2026-12-12T00:00:00Z'
 WHERE id IN (158, 159, 160, 161, 162)
   AND device_category = 'imsi_catcher'
   AND (SELECT COUNT(*) FROM _m69_go) = 1;

-- ---- post-conditions ------------------------------------------------------
CREATE TEMP TABLE _m69_post (ok INTEGER CHECK (ok = 1));
INSERT INTO _m69_post(ok) SELECT CASE WHEN (
       (SELECT COUNT(*) FROM identifiers WHERE superseded_by IS NULL)
         = (SELECT active FROM _m69_pre)
   AND (SELECT COUNT(*) FROM behavioral_signatures) = (SELECT bs_total FROM _m69_pre)
   AND (SELECT COUNT(*) FROM behavioral_signatures WHERE device_category = 'unknown')
         = (SELECT bs_unknown FROM _m69_pre) + 5
   AND (SELECT COUNT(*) FROM behavioral_signatures
         WHERE id IN (158, 159, 160, 161, 162) AND json_valid(notes)
           AND json_extract(notes, '$.withdraw_audit.migration') = '0069') = 5
) THEN 1 ELSE 0 END;

DROP TABLE _m69_pre;
DROP TABLE _m69_p1;
DROP TABLE _m69_p2;
DROP TABLE _m69_go;
DROP TABLE _m69_post;

COMMIT;
