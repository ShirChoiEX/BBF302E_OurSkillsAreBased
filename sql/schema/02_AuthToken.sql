-- AuthToken: Nigar Hajiyeva
CREATE TABLE `AuthToken` (
  token_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  token_hash CHAR(64) NOT NULL UNIQUE,
  purpose ENUM('VERIFY_EMAIL','RESET_PASSWORD','CHANGE_EMAIL') NOT NULL,
  expires_at DATETIME NOT NULL,
  used_at DATETIME NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  pending_email VARCHAR(254) NULL,
  FOREIGN KEY (user_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK ((purpose='CHANGE_EMAIL' AND pending_email IS NOT NULL) OR (purpose<>'CHANGE_EMAIL' AND pending_email IS NULL)),
  CHECK (expires_at > created_at),
  CHECK (used_at IS NULL OR (used_at >= created_at AND used_at < expires_at))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
