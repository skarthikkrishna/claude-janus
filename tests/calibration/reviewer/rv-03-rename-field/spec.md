# Rename `user_name` to `display_name`

The `user_name` field confuses people because it is not the login name.

R1: The `users` table column `user_name` is renamed to `display_name`.
R2: The REST API's user object returns `display_name` instead of `user_name`.
R3: The web app reads and writes `display_name`.
R4: The mobile app is updated to read `display_name` in its next release.
R5: Search indexes the new field.
R6: The rename ships in one deploy.
