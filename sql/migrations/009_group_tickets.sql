-- A group or company that paid can be added by name only: registered at once, no person, phone or email.
-- Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.
alter table tickets add column if not exists is_group boolean not null default false;
do $$
declare c text;
begin
    -- The old rule "a registered ticket must belong to a person" was created without a name.
    for c in select conname from pg_constraint
              where conrelid = 'tickets'::regclass and contype = 'c' and conname <> 'tickets_registered_has_person'
                and pg_get_constraintdef(oid) like '%registered_at IS NULL%attendee_id IS NOT NULL%'
    loop
        execute format('alter table tickets drop constraint %I', c);
    end loop;
end $$;
alter table tickets drop constraint if exists tickets_registered_has_person;
alter table tickets add constraint tickets_registered_has_person
    check (registered_at is null or attendee_id is not null or is_group);
