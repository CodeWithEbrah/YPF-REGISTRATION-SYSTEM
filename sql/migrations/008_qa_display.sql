-- What the big screen (and guests' phones) show of a Q&A pad: every question, only the QR code, or one chosen question.
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.
alter table qa_pads add column if not exists display text not null default 'all' check (display in ('all', 'qr', 'one'));
alter table qa_pads add column if not exists shown_entry bigint;  -- the question on screen when display = 'one'
