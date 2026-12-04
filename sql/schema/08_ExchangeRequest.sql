-- ExchangeRequest: Anthony Yua Ior
CREATE TABLE `ExchangeRequest` (
  request_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  conversation_id INT NOT NULL,
  requester_id INT NOT NULL,
  recipient_id INT NOT NULL,
  requester_skill_id INT NOT NULL,
  recipient_skill_id INT NOT NULL,
  status ENUM('PENDING','ACCEPTED','REJECTED','COMPLETED','CANCELED') NOT NULL DEFAULT 'PENDING',
  note TEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  responded_at DATETIME NULL,
  completed_at DATETIME NULL,
  FOREIGN KEY (conversation_id) REFERENCES `Conversation`(conversation_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (requester_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (recipient_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (requester_skill_id) REFERENCES `UserSkill`(user_skill_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (recipient_skill_id) REFERENCES `UserSkill`(user_skill_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK (requester_id <> recipient_id),
  CHECK (responded_at IS NULL OR responded_at >= created_at),
  CHECK ((status='COMPLETED' AND responded_at IS NOT NULL AND completed_at IS NOT NULL AND completed_at >= responded_at) OR (status<>'COMPLETED' AND completed_at IS NULL)),
  INDEX ix_request_inbox(recipient_id,status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
