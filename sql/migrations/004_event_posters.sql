-- One branded poster per event, each with its own share link (/poster/<code>).
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.

create table if not exists event_posters (
    event_id   bigint primary key references events (id) on delete cascade,
    code       text not null unique,          -- the public link: /poster/<code>
    image      bytea not null,
    mime       text not null,
    spot_x     real not null,                 -- photo circle centre, fraction of the poster width
    spot_y     real not null,                 -- ... and of its height
    spot_r     real not null,                 -- circle radius, fraction of the poster width
    caption    text not null default '',      -- suggested post text; the link is added after it
    updated_at timestamptz not null default now()
);
alter table event_posters enable row level security;

-- Visits and posters made now belong to an event. Rows from before this change were all for the first poster.
alter table poster_visits add column if not exists event_id bigint references events (id) on delete cascade;
alter table poster_makes  add column if not exists event_id bigint references events (id) on delete cascade;
update poster_visits set event_id = (select min(event_id) from event_posters) where event_id is null;
update poster_makes  set event_id = (select min(event_id) from event_posters) where event_id is null;
create index if not exists poster_makes_event on poster_makes (event_id, made_at);
