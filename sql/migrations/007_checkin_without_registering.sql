-- Guests of honour (e.g. seniors who paid but never used their link) can be checked in by name at the gate.
-- A checked-in ticket may now have no registration. Paste into Supabase -> SQL Editor -> Run. Safe to run more than once.
do $$
declare c text;
begin
    -- The old rule "status = 'link_sent' exactly when registered_at is empty" was created without a name.
    for c in select conname from pg_constraint
              where conrelid = 'tickets'::regclass and contype = 'c' and conname <> 'tickets_status_matches_registration'
                and pg_get_constraintdef(oid) like '%link_sent%registered_at IS NULL%'
    loop
        execute format('alter table tickets drop constraint %I', c);
    end loop;
end $$;
alter table tickets drop constraint if exists tickets_status_matches_registration;
alter table tickets add constraint tickets_status_matches_registration
    check (status = 'checked_in' or (status = 'link_sent') = (registered_at is null));
