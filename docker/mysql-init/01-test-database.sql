-- Runs once, when the MySQL volume is first created. The `saveup` database
-- and user come from the MYSQL_* variables in docker-compose.yml.
CREATE DATABASE IF NOT EXISTS saveup_test CHARACTER SET utf8mb4;
GRANT ALL PRIVILEGES ON saveup_test.* TO 'saveup'@'%';
