-- Emina Mandzukic: UserProfile, Review
START TRANSACTION;
SELECT user_id, bio FROM UserProfile WHERE user_id = 3;
UPDATE UserProfile SET bio = 'I offer weekly peer learning sessions at the library.' WHERE user_id = 3;
SELECT review_id, rating, comment FROM Review WHERE review_id = 1;
UPDATE Review SET comment = 'Useful exercises and clear explanations.' WHERE review_id = 1;
ROLLBACK;
