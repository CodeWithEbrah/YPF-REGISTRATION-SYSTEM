-- Feedback form (/feedback) and the automatic thank-you email the morning after an event.
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.

-- Set when the thank-you email was sent, so nobody gets it twice.
alter table tickets add column if not exists thanks_sent_at timestamptz;

-- One answer per email per event: sending the form again replaces the earlier answer.
create table if not exists event_feedback (
    id           bigint generated always as identity primary key,
    event_id     bigint not null references events (id) on delete cascade,
    name         text not null,
    email        text not null check (email = lower(trim(email))),
    answers      jsonb not null,           -- {question key: answer}; the questions are listed in routes/feedback.py
    submitted_at timestamptz not null default now(),
    unique (event_id, email)
);
alter table event_feedback enable row level security;
