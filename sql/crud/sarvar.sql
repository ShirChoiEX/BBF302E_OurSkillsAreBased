-- Sarvar Abdulloev: Report and SystemSetting. Select generated records by their role/state.
START TRANSACTION;
SELECT user_id INTO @admin_id FROM `User` WHERE username='admin1' AND role='ADMIN';
SELECT report_id INTO @report_id FROM Report WHERE status='OPEN' ORDER BY report_id LIMIT 1;
SELECT report_id,reason,status FROM Report WHERE report_id=@report_id;
UPDATE Report SET status='UNDER_REVIEW',handled_by_id=@admin_id
WHERE report_id=@report_id AND status='OPEN';
SELECT report_id,status,handled_by_id FROM Report WHERE report_id=@report_id;
-- Create: the admin reports the member who sent a chat report.
SELECT r.report_id,r.reporter_id,r.conversation_id INTO @first_id,@other_id,@chat_id FROM Report r
WHERE r.status IN ('OPEN','UNDER_REVIEW') AND r.conversation_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM Report x WHERE x.conversation_id=r.conversation_id AND x.reported_user_id=r.reporter_id)
ORDER BY r.report_id LIMIT 1;
INSERT INTO Report(reporter_id,reported_user_id,conversation_id,reason,details)
VALUES(@admin_id,@other_id,@chat_id,'Inappropriate language','Both members were abusive in this chat.');
SET @new_id=LAST_INSERT_ID();
SELECT report_id,reporter_id,reported_user_id,conversation_id,status FROM Report WHERE report_id=@new_id;
-- Delete: only a DISMISSED report. The first DELETE changes nothing because the report is still OPEN.
DELETE FROM Report WHERE report_id=@new_id AND status='DISMISSED';
UPDATE Report SET status='DISMISSED',handled_by_id=@admin_id WHERE report_id=@new_id;
DELETE FROM Report WHERE report_id=@new_id AND status='DISMISSED';
SELECT COUNT(*) AS remaining FROM Report WHERE report_id=@new_id;
SELECT setting_key,setting_value FROM SystemSetting;
UPDATE SystemSetting SET setting_value=0.4000,updated_by_id=@admin_id WHERE setting_key='rating_weight';
ROLLBACK;
