-- SystemSetting: 6 synthetic rows. Responsible: Sarvar Abdulloev
INSERT INTO `SystemSetting` (`setting_key`, `setting_value`, `description`, `updated_by_id`, `updated_at`) VALUES
('rating_weight', '0.3500', 'Weight of average rating in search and popularity scores', 1, '2026-11-13 17:11:26'),
('exchange_weight', '0.2500', 'Weight of completed exchanges in the popularity score', 2, '2026-10-08 08:35:14'),
('skill_match_weight', '0.2500', 'Weight of mutual skill match in recommendations', 1, '2026-11-09 14:45:09'),
('activity_weight', '0.1500', 'Weight of recent activity in search and popularity scores', 2, '2026-10-19 03:20:34'),
('search_limit', '20.0000', 'Number of search results per page', 1, '2026-11-05 22:03:18'),
('recommendation_limit', '10.0000', 'Number of recommended users shown', 2, '2026-12-05 06:01:28');
