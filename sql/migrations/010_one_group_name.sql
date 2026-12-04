-- A group or company name can be on an event's guest list only once (stops double clicks adding it twice).
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.
create unique index if not exists tickets_one_group_name on tickets (event_id, lower(name)) where is_group;
