-- Who opened the poster page and who made a poster (admin page: Reports -> Poster maker).
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.

-- One row per visitor (a hash of their network address and browser, not the address itself).
create table if not exists poster_visits (
    visitor  text primary key,
    first_at timestamptz not null default now(),
    last_at  timestamptz not null default now(),
    opens    integer not null default 1
);

-- One row per name a visitor put on a downloaded or shared poster. The photo is never sent.
create table if not exists poster_makes (
    id       bigint generated always as identity primary key,
    visitor  text not null,
    name     text not null,
    made_at  timestamptz not null default now()
);
create unique index if not exists poster_makes_once on poster_makes (visitor, lower(name));

alter table poster_visits enable row level security;
alter table poster_makes  enable row level security;
