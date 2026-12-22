-- Run in an empty skills_exchange database. MySQL 8.0.16+.

-- User: Nigar Hajiyeva
CREATE TABLE `User` (
  user_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  email VARCHAR(254) NOT NULL UNIQUE,
  username VARCHAR(50) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  full_name VARCHAR(100) NOT NULL,
  role ENUM('USER','ADMIN') NOT NULL DEFAULT 'USER',
  status ENUM('PENDING','ACTIVE','BANNED','DELETED') NOT NULL DEFAULT 'PENDING',
  verified_at DATETIME NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  last_active_at DATETIME NULL,
  deleted_at DATETIME NULL,
  CHECK (CHAR_LENGTH(TRIM(username)) > 0),
  CHECK ((status = 'DELETED' AND deleted_at IS NOT NULL) OR (status <> 'DELETED' AND deleted_at IS NULL)),
  INDEX ix_user_status_active(status,last_active_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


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


-- UserProfile: Emina Mandzukic
-- One profile per user. user_id is both the primary key and the foreign key to User,
-- so a user has at most one profile (a weak entity). Contact email and phone are private.
CREATE TABLE `UserProfile` (
  user_id INT NOT NULL PRIMARY KEY,
  bio TEXT NULL,
  profile_image_url VARCHAR(500) NULL,
  contact_email VARCHAR(254) NULL,
  contact_phone VARCHAR(30) NULL,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES `User`(user_id) ON DELETE CASCADE ON UPDATE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- Skill: Rafi Putra Abdurrahman
CREATE TABLE `Skill` (
  skill_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  skill_name VARCHAR(100) NOT NULL UNIQUE,
  category VARCHAR(80) NOT NULL,
  description TEXT NULL,
  is_active BOOLEAN NOT NULL DEFAULT TRUE,
  CHECK (is_active IN (0,1)),
  CHECK (CHAR_LENGTH(TRIM(skill_name))>0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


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


-- ExchangeRequest: Anthony Yua Ior
CREATE TABLE `ExchangeRequest` (
  request_id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
  requester_skill_id INT NOT NULL,
  recipient_skill_id INT NOT NULL,
  status ENUM('PENDING','ACCEPTED','REJECTED','COMPLETED','CANCELED') NOT NULL DEFAULT 'PENDING',
  note TEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  responded_at DATETIME NULL,
  completed_at DATETIME NULL,
  FOREIGN KEY (requester_skill_id) REFERENCES `UserSkill`(user_skill_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  FOREIGN KEY (recipient_skill_id) REFERENCES `UserSkill`(user_skill_id) ON DELETE RESTRICT ON UPDATE RESTRICT,
  CHECK (responded_at IS NULL OR responded_at >= created_at),
  CHECK ((status='COMPLETED' AND responded_at IS NOT NULL AND completed_at IS NOT NULL AND completed_at >= responded_at) OR (status<>'COMPLETED' AND completed_at IS NULL)),
  INDEX ix_request_inbox(recipient_skill_id,status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

-- BCNF: requester, recipient and conversation are not stored, because the two listings
-- determine them. Each listing has one owner (UserSkill.user_id), and each pair of users
-- has exactly one Conversation (UNIQUE user_low_id, user_high_id).
-- The view joins them back for reading, and writes go to ExchangeRequest. The application
-- checks that the two listings belong to two different members of an existing
-- conversation (IR-06), and sql/03_verify.sql re-checks it.
CREATE OR REPLACE VIEW `ExchangeRequestUsers` AS
SELECT e.request_id, c.conversation_id,
       rs.user_id AS requester_id, ts.user_id AS recipient_id,
       e.requester_skill_id, e.recipient_skill_id, e.status, e.note,
       e.created_at, e.responded_at, e.completed_at
FROM `ExchangeRequest` e
JOIN `UserSkill` rs ON rs.user_skill_id = e.requester_skill_id
JOIN `UserSkill` ts ON ts.user_skill_id = e.recipient_skill_id
JOIN `Conversation` c ON c.user_low_id = LEAST(rs.user_id, ts.user_id)
                     AND c.user_high_id = GREATEST(rs.user_id, ts.user_id);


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

