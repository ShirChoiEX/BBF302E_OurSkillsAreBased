-- Sarvar Abdulloev: Report and SystemSetting. Select generated records by their role/state.
START TRANSACTION;
SELECT user_id INTO @admin_id FROM `User` WHERE username='admin1' AND role='ADMIN';
SELECT report_id INTO @report_id FROM Report WHERE status='OPEN' ORDER BY report_id LIMIT 1;
SELECT report_id,reason,status FROM Report WHERE report_id=@report_id;
UPDATE Report SET status='UNDER_REVIEW',handled_by_id=@admin_id
WHERE report_id=@report_id AND status='OPEN';
SELECT report_id,status,handled_by_id FROM Report WHERE report_id=@report_id;
SELECT setting_key,setting_value FROM SystemSetting;
UPDATE SystemSetting SET setting_value=0.4000,updated_by_id=@admin_id WHERE setting_key='rating_weight';
ROLLBACK;
