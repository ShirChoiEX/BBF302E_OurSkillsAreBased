-- Report: Sarvar Abdulloev
CREATE TABLE `Report` (
  report_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  reporter_id INT NOT NULL,
  reported_user_id INT NOT NULL,
  conversation_id INT NULL,
  reason VARCHAR(120) NOT NULL,
  details TEXT NULL,
  status ENUM('OPEN','UNDER_REVIEW','RESOLVED','DISMISSED') NOT NULL DEFAULT 'OPEN',
  handled_by_id INT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (reporter_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (reported_user_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (conversation_id) REFERENCES `Conversation`(conversation_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (handled_by_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK (reporter_id <> reported_user_id),
  CHECK (CHAR_LENGTH(TRIM(reason))>0),
  INDEX ix_report_queue(status,created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
