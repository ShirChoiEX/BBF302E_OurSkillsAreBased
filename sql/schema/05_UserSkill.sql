-- UserSkill: Rafi Putra Abdurrahman
CREATE TABLE `UserSkill` (
  user_skill_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  skill_id INT NOT NULL,
  skill_type ENUM('OFFER','LEARN') NOT NULL,
  proficiency ENUM('BEGINNER','INTERMEDIATE','ADVANCED') NULL,
  description TEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  FOREIGN KEY (user_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (skill_id) REFERENCES `Skill`(skill_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  UNIQUE(user_id,skill_id,skill_type),
  CHECK (is_active IN (0,1)),
  INDEX ix_listing_search(skill_id,skill_type,is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
