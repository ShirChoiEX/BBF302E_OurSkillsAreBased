-- UserProfile: Emina Mandzukic
-- one profile per user (weak entity)
CREATE TABLE `UserProfile` (
  user_id INT NOT NULL PRIMARY KEY,
  bio TEXT NULL,
  profile_image_url VARCHAR(500) NULL,
  contact_email VARCHAR(254) NULL,
  contact_phone VARCHAR(30) NULL,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES `User`(user_id) ON DELETE CASCADE ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
