-- Message: Anthony Yua Ior
CREATE TABLE `Message` (
  message_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  conversation_id INT NOT NULL,
  sender_id INT NOT NULL,
  message_text TEXT NOT NULL,
  sent_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  read_at DATETIME NULL,
  FOREIGN KEY (conversation_id) REFERENCES `Conversation`(conversation_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (sender_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK (CHAR_LENGTH(TRIM(message_text))>0),
  CHECK (read_at IS NULL OR read_at >= sent_at),
  INDEX ix_message_history(conversation_id,sent_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
