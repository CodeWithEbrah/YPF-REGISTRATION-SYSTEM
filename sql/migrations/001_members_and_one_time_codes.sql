-- Update for a database created with an earlier schema.sql.
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.

-- Members (the "contacts" table) can now keep each person's profession.
alter table contacts add column if not exists profession text;
create index if not exists contacts_name_lower on contacts (lower(name));

-- New staff log in with a one-time code and must then choose their own password.
alter table users add column if not exists must_change_password boolean not null default false;
