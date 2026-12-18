-- Bulk email history (/admin/email): who sent what, when, and to whom.
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.
create table if not exists email_sends (
    id            bigint generated always as identity primary key,
    sent_at       timestamptz not null default now(),
    sent_by       text not null,               -- the admin's name
    sender        text not null,               -- "YPF Events <noreply@ypfkenya.org>"
    subject       text not null,
    list_id       integer,                     -- Brevo list, if one was chosen
    list_name     text,
    list_count    integer,                     -- contacts on the list when it was sent
    typed_emails  text[] not null default '{}',
    scheduled_for timestamptz,                 -- empty when sent straight away
    campaign_id   integer,                     -- Brevo campaign number for a list send
    content       jsonb not null               -- the form fields, to show the email again
);
create index if not exists email_sends_recent on email_sends (sent_at desc);
alter table email_sends enable row level security;
