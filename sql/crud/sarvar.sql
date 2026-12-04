-- Sarvar Abdulloev: Report, SystemSetting
START TRANSACTION;
SELECT report_id, reason, status FROM Report WHERE status = 'OPEN';
UPDATE Report SET status = 'UNDER_REVIEW', handled_by_id = 1 WHERE report_id = 1 AND status = 'OPEN';
SELECT setting_key, setting_value FROM SystemSetting;
UPDATE SystemSetting SET setting_value = 0.4000, updated_by_id = 1 WHERE setting_key = 'rating_weight';
ROLLBACK;
