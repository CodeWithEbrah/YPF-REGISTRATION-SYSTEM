-- Live Q&A pads: guests scan a QR code and type questions that everyone sees as they are typed.
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.

create table if not exists qa_pads (
    id         bigint generated always as identity primary key,
    event_id   bigint not null references events (id) on delete cascade,
    code       text not null unique,         -- the public link: /qa/<code>
    title      text not null,
    opens_at   timestamptz not null,
    closes_at  timestamptz not null,
    created_at timestamptz not null default now()
);

-- Every change takes the next number, so screens only fetch what changed since they last looked.
create sequence if not exists qa_version;
create table if not exists qa_entries (
    id         bigint generated always as identity primary key,
    pad_id     bigint not null references qa_pads (id) on delete cascade,
    author     text not null default '',      -- name the guest gave (optional)
    token_hash text not null,                 -- hash of the guest's device key: only they can edit their draft
    body       text not null default '',
    status     text not null default 'typing' check (status in ('typing', 'sent', 'removed')),
    updated_at timestamptz not null default now(),
    sent_at    timestamptz,
    version    bigint not null default nextval('qa_version')
);
create index if not exists qa_entries_feed on qa_entries (pad_id, version);

alter table qa_pads    enable row level security;
alter table qa_entries enable row level security;
