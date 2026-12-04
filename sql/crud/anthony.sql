-- Anthony Yua Ior: Conversation, Message, ExchangeRequest
START TRANSACTION;
SELECT conversation_id, user_low_id, user_high_id FROM Conversation WHERE conversation_id = 1;
UPDATE Conversation SET initiated_from_user_skill_id = NULL WHERE conversation_id = 1;
SELECT message_id, message_text, read_at FROM Message WHERE conversation_id = 1 ORDER BY sent_at;
UPDATE Message SET read_at = '2026-12-04 09:00:00' WHERE message_id = 1 AND read_at IS NULL;
SELECT request_id, status FROM ExchangeRequest WHERE recipient_id = (SELECT recipient_id FROM ExchangeRequest WHERE request_id = 101);
-- Simulate the seeded recipient accepting request 101. Authentication is future Flask work.
UPDATE ExchangeRequest SET status = 'ACCEPTED', responded_at = '2026-11-02 09:00:00'
WHERE request_id = 101 AND status = 'PENDING';
ROLLBACK;
