-- Anthony Yua Ior: Conversation, Message, ExchangeRequest CRUD examples.
-- Run after the schema and seed imports. All changes are rolled back.
-- The chosen users have active OFFER listings and no existing direct chat.
START TRANSACTION;

SELECT low_listing.user_id, high_listing.user_id,
       low_listing.user_skill_id, high_listing.user_skill_id
INTO @low_user_id, @high_user_id, @low_listing_id, @high_listing_id
FROM UserSkill AS low_listing
JOIN `User` AS low_user ON low_user.user_id = low_listing.user_id
JOIN UserSkill AS high_listing ON low_listing.user_id < high_listing.user_id
JOIN `User` AS high_user ON high_user.user_id = high_listing.user_id
LEFT JOIN Conversation AS existing_chat
  ON existing_chat.user_low_id = low_listing.user_id
 AND existing_chat.user_high_id = high_listing.user_id
WHERE low_user.status = 'ACTIVE' AND high_user.status = 'ACTIVE'
  AND low_listing.skill_type = 'OFFER' AND low_listing.is_active = TRUE
  AND high_listing.skill_type = 'OFFER' AND high_listing.is_active = TRUE
  AND existing_chat.conversation_id IS NULL
ORDER BY low_listing.user_id, high_listing.user_id,
         low_listing.user_skill_id, high_listing.user_skill_id
LIMIT 1;

-- Conversation: CREATE, READ, UPDATE, DELETE.
INSERT INTO Conversation (user_low_id, user_high_id, initiated_from_user_skill_id)
VALUES (@low_user_id, @high_user_id, @high_listing_id);
SET @conversation_id = LAST_INSERT_ID();
SELECT conversation_id, user_low_id, user_high_id, initiated_from_user_skill_id
FROM Conversation WHERE conversation_id = @conversation_id;
UPDATE Conversation SET initiated_from_user_skill_id = NULL
WHERE conversation_id = @conversation_id;

-- Message: CREATE, READ, UPDATE, DELETE.
INSERT INTO Message (conversation_id, sender_id, message_text)
VALUES (@conversation_id, @low_user_id, 'Temporary CRUD demonstration message');
SET @message_id = LAST_INSERT_ID();
SELECT message_id, sender_id, message_text, read_at
FROM Message WHERE conversation_id = @conversation_id ORDER BY sent_at, message_id;
UPDATE Message SET read_at = NOW()
WHERE message_id = @message_id AND read_at IS NULL;

-- ExchangeRequest: CREATE, READ, UPDATE, DELETE.
-- The two listings belong to the conversation's participants. Requester, recipient and
-- conversation are not stored (BCNF): they follow from the listings, read through ExchangeRequestUsers.
INSERT INTO ExchangeRequest
  (requester_skill_id, recipient_skill_id, status, note)
VALUES
  (@low_listing_id, @high_listing_id, 'PENDING', 'Temporary CRUD demonstration');
SET @request_id = LAST_INSERT_ID();
SELECT request_id, conversation_id, requester_id, recipient_id, status
FROM ExchangeRequestUsers WHERE request_id = @request_id;
UPDATE ExchangeRequest
SET status = 'ACCEPTED', responded_at = NOW()
WHERE request_id = @request_id AND status = 'PENDING';

-- DELETE as the app does it (DELETE /api/exchanges/{id}): only the requester, only while PENDING.
-- Nothing references a pending request yet: consent needs ACCEPTED, reviews need COMPLETED.
INSERT INTO ExchangeRequest (requester_skill_id, recipient_skill_id, status, note)
VALUES (@low_listing_id, @high_listing_id, 'PENDING', 'Temporary request to delete');
SET @pending_request_id = LAST_INSERT_ID();
DELETE FROM ExchangeRequest
WHERE request_id = @pending_request_id AND status = 'PENDING'
  AND requester_skill_id IN (SELECT user_skill_id FROM UserSkill WHERE user_id = @low_user_id);
SELECT COUNT(*) AS pending_request_left FROM ExchangeRequest WHERE request_id = @pending_request_id;

-- Clean up the rest of the demonstration, child records before their referenced conversation.
DELETE FROM ExchangeRequest WHERE request_id = @request_id;
DELETE FROM Message WHERE message_id = @message_id;
DELETE FROM Conversation WHERE conversation_id = @conversation_id;
ROLLBACK;
