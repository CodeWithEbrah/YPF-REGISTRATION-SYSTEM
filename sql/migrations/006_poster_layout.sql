-- Admins can place the "I'LL BE ATTENDING" ribbon and the name separately from the photo, each with its own size.
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.
-- layout: {"badge": {"x", "y", "size"}, "name": {"x", "y", "size"}} as fractions of the poster; empty = under the photo.
alter table event_posters add column if not exists layout jsonb;
