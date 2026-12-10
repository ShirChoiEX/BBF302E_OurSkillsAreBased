-- Rafi Putra Abdurrahman: Skill and UserSkill, using the team's generated demo account.
-- Temporary records are removed and the transaction is rolled back.
START TRANSACTION;
SELECT user_id INTO @owner_id FROM `User` WHERE username='demo1' AND status='ACTIVE';
INSERT INTO Skill(skill_name,category,description)
VALUES('Temporary CRUD Skill','Communication','Temporary example for the database demonstration.');
SET @skill_id=LAST_INSERT_ID();
SELECT skill_id,skill_name,category FROM Skill WHERE skill_id=@skill_id;
UPDATE Skill SET description='Updated temporary skill description.' WHERE skill_id=@skill_id;
INSERT INTO UserSkill(user_id,skill_id,skill_type,proficiency,description)
VALUES(@owner_id,@skill_id,'OFFER','INTERMEDIATE','Available on Saturday.');
SET @listing_id=LAST_INSERT_ID();
SELECT user_skill_id,user_id,skill_type,description FROM UserSkill WHERE user_skill_id=@listing_id;
UPDATE UserSkill SET description='Available on Sunday.' WHERE user_skill_id=@listing_id;
DELETE FROM UserSkill WHERE user_skill_id=@listing_id;
DELETE FROM Skill WHERE skill_id=@skill_id;
ROLLBACK;
