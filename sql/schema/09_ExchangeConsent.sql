-- ExchangeConsent: Nigar Hajiyeva
CREATE TABLE `ExchangeConsent` (
  request_id INT NOT NULL,
  user_id INT NOT NULL,
  consented_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  revoked_at DATETIME NULL,
  PRIMARY KEY(request_id,user_id),
  FOREIGN KEY (request_id) REFERENCES `ExchangeRequest`(request_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (user_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK (revoked_at IS NULL OR revoked_at >= consented_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
