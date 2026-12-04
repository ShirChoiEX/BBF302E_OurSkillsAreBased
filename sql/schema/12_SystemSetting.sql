-- SystemSetting: Sarvar Abdulloev
CREATE TABLE `SystemSetting` (
  setting_key VARCHAR(80) NOT NULL PRIMARY KEY,
  setting_value DECIMAL(10,4) NOT NULL,
  description VARCHAR(255) NULL,
  updated_by_id INT NULL,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (updated_by_id) REFERENCES `User`(user_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK ((setting_key IN ('rating_weight','exchange_weight','skill_match_weight','activity_weight') AND setting_value BETWEEN 0 AND 1) OR (setting_key IN ('search_limit','recommendation_limit') AND setting_value BETWEEN 1 AND 100 AND setting_value=FLOOR(setting_value)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

