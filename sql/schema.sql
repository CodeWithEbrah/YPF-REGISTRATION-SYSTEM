-- YPF Events Registration & Check-in System
-- Creates every table, rule and index from scratch.
-- Paste the whole file into Supabase -> SQL Editor -> Run. Safe to run only on an EMPTY database.
-- All times are stored in UTC (timestamptz); the app shows them in East Africa Time.

-- Login accounts for admins and gate staff. Guests never log in.
create table users (
    id            bigint generated always as identity primary key,
    name          text not null,
    email         text not null unique check (email = lower(trim(email))),
    password_hash text not null,
    role          text not null check (role in ('admin', 'staff')),
    active        boolean not null default true,
    must_change_password boolean not null default false,  -- true while the account still uses a one-time code
    created_at    timestamptz not null default now()
);

create table events (
    id            bigint generated always as identity primary key,
    name          text not null,
    date          date not null,
    venue         text not null default '',
    active        boolean not null default false,
    is_test       boolean not null default false,  -- test events show a TEST banner everywhere
    brevo_list_id integer,                          -- Brevo list that this event's attendees are added to
    created_at    timestamptz not null default now()
);
-- Only one event can be the active (open) event at a time.
create unique index events_one_active on events (active) where active;

-- YPF members (shown as "Members" in the app): imported from Brevo CSV or Excel,
-- searched when sending links.
create table contacts (
    id         bigint generated always as identity primary key,
    name       text not null default '',
    phone      text check (phone ~ '^\+[1-9][0-9]{6,14}$'),
    email      text not null unique check (email = lower(trim(email))),
    profession text,
    updated_at timestamptz not null default now()
);
create index contacts_name_lower on contacts (lower(name));

-- People who actually registered. One row per real person across all events.
-- Phone and email each identify exactly one person.
create table attendees (
    id               bigint generated always as identity primary key,
    name             text not null,
    phone            text not null unique check (phone ~ '^\+[1-9][0-9]{6,14}$'),
    email            text unique check (email = lower(trim(email))),  -- empty only for guests registered at the gate without email
    consent_given_at timestamptz not null,
    brevo_synced_at  timestamptz,          -- empty = sync pending or failed
    brevo_sync_error text,                 -- last Brevo error, shown to admins
    created_at       timestamptz not null default now(),
    updated_at       timestamptz not null default now()
);

-- One ticket per guest per event. Holds the personal link and tracks the guest.
create table tickets (
    id              uuid primary key,
    event_id        bigint not null references events (id),
    name            text not null,
    email           text check (email = lower(trim(email))),
    token_hash      text not null unique,   -- SHA-256 of the link token; the token itself is never stored
    link_sent_at    timestamptz,            -- empty = the link email has not gone out (yet)
    registered_at   timestamptz,            -- set once = link used up
    attendee_id     bigint references attendees (id),
    status          text not null default 'link_sent'
                    check (status in ('link_sent', 'registered', 'checked_in')),
    checked_in_at   timestamptz,
    checked_in_by   text,
    welcome_sent_at timestamptz,
    is_group        boolean not null default false,  -- a paid group or company, added by name only
    thanks_sent_at  timestamptz,                     -- the thank-you email the morning after the event
    created_at      timestamptz not null default now(),
    unique (event_id, email),               -- one ticket per email per event
    unique (event_id, attendee_id),         -- one ticket per person per event
    -- Keep status and timestamps in agreement so the data can never contradict itself.
    -- A guest of honour can be checked in by name without ever registering.
    constraint tickets_status_matches_registration
        check (status = 'checked_in' or (status = 'link_sent') = (registered_at is null)),
    constraint tickets_registered_has_person
        check (registered_at is null or attendee_id is not null or is_group),
    check ((status = 'checked_in') = (checked_in_at is not null))
);
create index tickets_event_status on tickets (event_id, status);
create index tickets_email on tickets (email);
create unique index tickets_one_group_name on tickets (event_id, lower(name)) where is_group;

-- Permanent record of every check-in and undo.
create table checkin_log (
    id         bigint generated always as identity primary key,
    ticket_id  uuid not null references tickets (id),
    action     text not null check (action in ('check_in', 'undo')),
    staff_user text not null,
    timestamp  timestamptz not null default now()
);

-- The log may never be edited or deleted.
create function checkin_log_read_only() returns trigger language plpgsql as $$
begin
    raise exception 'checkin_log is permanent and cannot be changed';
end $$;
create trigger checkin_log_no_change before update or delete on checkin_log
    for each row execute function checkin_log_read_only();

-- Counts failed attempts (wrong links, wrong passwords) per IP address to slow down guessing.
create table rate_limits (
    key          text not null,
    window_start timestamptz not null,
    hits         integer not null default 0,
    primary key (key, window_start)
);

-- Live Q&A pads (/qa/<code>): questions everyone sees as they are typed, open only between opens_at and closes_at.
create table qa_pads (
    id         bigint generated always as identity primary key,
    event_id   bigint not null references events (id) on delete cascade,
    code       text not null unique,
    title      text not null,
    opens_at   timestamptz not null,
    closes_at  timestamptz not null,
    created_at timestamptz not null default now(),
    display    text not null default 'all' check (display in ('all', 'qr', 'one')),  -- what the screen and phones show
    shown_entry bigint                        -- the question on screen when display = 'one'
);
-- Every change takes the next number, so screens only fetch what changed since they last looked.
create sequence qa_version;
create table qa_entries (
    id         bigint generated always as identity primary key,
    pad_id     bigint not null references qa_pads (id) on delete cascade,
    author     text not null default '',      -- unused: questions are anonymous
    token_hash text not null,                 -- hash of the guest's device key: only they can edit their draft
    body       text not null default '',
    status     text not null default 'typing' check (status in ('typing', 'sent', 'removed')),
    updated_at timestamptz not null default now(),
    sent_at    timestamptz,
    version    bigint not null default nextval('qa_version')
);
create index qa_entries_feed on qa_entries (pad_id, version);

-- Poster maker: one branded poster per event, shared as /poster/<code>.
create table event_posters (
    event_id   bigint primary key references events (id) on delete cascade,
    code       text not null unique,          -- the public link: /poster/<code>
    image      bytea not null,
    mime       text not null,
    spot_x     real not null,                 -- photo circle centre, fraction of the poster width
    spot_y     real not null,                 -- ... and of its height
    spot_r     real not null,                 -- circle radius, fraction of the poster width
    caption    text not null default '',      -- suggested post text; the link is added after it
    layout     jsonb,                         -- ribbon and name: {badge|name: {x, y, size}}; empty = under the photo
    updated_at timestamptz not null default now()
);
-- One row per visitor per poster (hash of poster + address + browser), one per name put on a poster.
create table poster_visits (
    visitor  text primary key,
    event_id bigint references events (id) on delete cascade,
    first_at timestamptz not null default now(),
    last_at  timestamptz not null default now(),
    opens    integer not null default 1
);
create table poster_makes (
    id       bigint generated always as identity primary key,
    event_id bigint references events (id) on delete cascade,
    visitor  text not null,
    name     text not null,
    made_at  timestamptz not null default now()
);
create unique index poster_makes_once on poster_makes (visitor, lower(name));
create index poster_makes_event on poster_makes (event_id, made_at);

-- Feedback form (/feedback): one answer per email per event; sending again replaces it.
create table event_feedback (
    id           bigint generated always as identity primary key,
    event_id     bigint not null references events (id) on delete cascade,
    name         text not null,
    email        text not null check (email = lower(trim(email))),
    answers      jsonb not null,           -- {question key: answer}; the questions are listed in routes/feedback.py
    submitted_at timestamptz not null default now(),
    unique (event_id, email)
);

-- Bulk email history (/admin/email): who sent what, when, and to whom.
create table email_sends (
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
create index email_sends_recent on email_sends (sent_at desc);

-- The app connects with the database password, so Supabase's public API should not see these tables.
alter table users       enable row level security;
alter table events      enable row level security;
alter table contacts    enable row level security;
alter table attendees   enable row level security;
alter table tickets     enable row level security;
alter table checkin_log enable row level security;
alter table rate_limits enable row level security;
alter table event_posters enable row level security;
alter table qa_pads       enable row level security;
alter table qa_entries    enable row level security;
alter table poster_visits enable row level security;
alter table poster_makes  enable row level security;
alter table event_feedback enable row level security;
alter table email_sends    enable row level security;
