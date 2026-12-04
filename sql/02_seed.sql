-- Run only after schema creation, with empty tables.
SET NAMES utf8mb4;
START TRANSACTION;
SOURCE sql/seed/01_User.sql;
SOURCE sql/seed/02_AuthToken.sql;
SOURCE sql/seed/03_UserProfile.sql;
SOURCE sql/seed/04_Skill.sql;
SOURCE sql/seed/05_UserSkill.sql;
SOURCE sql/seed/06_Conversation.sql;
SOURCE sql/seed/07_Message.sql;
SOURCE sql/seed/08_ExchangeRequest.sql;
SOURCE sql/seed/09_ExchangeConsent.sql;
SOURCE sql/seed/10_Review.sql;
SOURCE sql/seed/11_Report.sql;
SOURCE sql/seed/12_SystemSetting.sql;
COMMIT;
