-- ExchangeRequest: Anthony Yua Ior
CREATE TABLE `ExchangeRequest` (
  request_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  requester_skill_id INT NOT NULL,
  recipient_skill_id INT NOT NULL,
  status ENUM('PENDING','ACCEPTED','REJECTED','COMPLETED','CANCELED') NOT NULL DEFAULT 'PENDING',
  note TEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  responded_at DATETIME NULL,
  completed_at DATETIME NULL,
  FOREIGN KEY (requester_skill_id) REFERENCES `UserSkill`(user_skill_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (recipient_skill_id) REFERENCES `UserSkill`(user_skill_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK (responded_at IS NULL OR responded_at >= created_at),
  CHECK ((status='COMPLETED' AND responded_at IS NOT NULL AND completed_at IS NOT NULL AND completed_at >= responded_at) OR (status<>'COMPLETED' AND completed_at IS NULL)),
  INDEX ix_request_inbox(recipient_skill_id,status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- BCNF: requester, recipient and conversation are not stored, because the two listings
-- determine them. Each listing has one owner (UserSkill.user_id), and each pair of users
-- has exactly one Conversation (UNIQUE user_low_id, user_high_id).
-- The view joins them back for reading, and writes go to ExchangeRequest. The application
-- checks that the two listings belong to two different members of an existing
-- conversation (IR-06), and sql/03_verify.sql re-checks it.
CREATE OR REPLACE VIEW `ExchangeRequestUsers` AS
SELECT e.request_id, c.conversation_id,
       rs.user_id AS requester_id, ts.user_id AS recipient_id,
       e.requester_skill_id, e.recipient_skill_id, e.status, e.note,
       e.created_at, e.responded_at, e.completed_at
FROM `ExchangeRequest` e
JOIN `UserSkill` rs ON rs.user_skill_id = e.requester_skill_id
JOIN `UserSkill` ts ON ts.user_skill_id = e.recipient_skill_id
JOIN `Conversation` c ON c.user_low_id = LEAST(rs.user_id, ts.user_id)
                     AND c.user_high_id = GREATEST(rs.user_id, ts.user_id);
