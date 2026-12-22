-- Review: Emina Mandzukic
-- One row per review. A reviewer can review each exchange only once (the UNIQUE key),
-- the rating is 1 to 5 and nobody can review themselves (the two CHECKs).
-- RESTRICT foreign keys keep reviews when users or exchanges would be deleted.
CREATE TABLE `Review` (
  review_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  exchange_request_id INT NOT NULL,
  reviewer_id INT NOT NULL,
  reviewed_user_id INT NOT NULL,
  rating INT NOT NULL,
  comment TEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (exchange_request_id) REFERENCES `ExchangeRequest`(request_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (reviewer_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (reviewed_user_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK (reviewer_id <> reviewed_user_id),
  CHECK (rating BETWEEN 1 AND 5),
  UNIQUE(exchange_request_id,reviewer_id),
  INDEX ix_review_received(reviewed_user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
