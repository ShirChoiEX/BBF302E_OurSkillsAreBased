-- Conversation: Anthony Yua Ior
CREATE TABLE `Conversation` (
  conversation_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_low_id INT NOT NULL,
  user_high_id INT NOT NULL,
  initiated_from_user_skill_id INT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_low_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (user_high_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (initiated_from_user_skill_id) REFERENCES `UserSkill`(user_skill_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK (user_low_id < user_high_id),
  UNIQUE(user_low_id,user_high_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
