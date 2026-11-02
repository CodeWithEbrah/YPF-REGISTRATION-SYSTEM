-- Speeds up the Members pages (event counts and history are looked up by email).
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once. The app also works without it.
create index if not exists tickets_email on tickets (email);
