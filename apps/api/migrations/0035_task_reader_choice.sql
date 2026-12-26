-- Which decision model reads this workspace's tasks. NULL means the server's own setting, 'off'
-- means none, anything else is a model the server allows. Servers that do not know the column
-- leave it alone, and read with their own setting.
ALTER TABLE core.preferences ADD COLUMN task_reader text;
