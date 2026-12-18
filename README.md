# YPF Events Registration & Check-in System

Guests who have paid get a personal, single-use link by email. They register through it,
and they are saved to Brevo. On the night, gate staff find them by name and check them in.

- **Live address:** https://register.ypfkenya.org
- **Built with:** Python + Flask, HTML/CSS/JS, PostgreSQL on Supabase, hosted on Vercel, emails and contacts through Brevo.

**Status:** all three phases are built: registration side, gate check-in, and dashboard/exports.

---

## How the project is organised

| Path | What it does |
|---|---|
| `app.py` | Starts the app. Vercel finds the Flask `app` here. Also the daily job and error pages. |
| `auth.py` | Staff/admin login, page protection, form protection |
| `db.py` | Database connection (Supabase transaction pooler) and the attempt limiter |
| `brevo.py` | Saving contacts to Brevo and sending template emails |
| `helpers.py` | Phone/email cleaning, link tokens, East Africa Time, CSV reading |
| `routes/register.py` | The public guest page `/register/<token>` |
| `routes/admin.py` | Admin pages: guests and links, contact import, events, staff accounts |
| `routes/feedback.py` | The feedback form, its admin results page, and the morning-after thank-you email |
| `routes/bulk_email.py` | Bulk email: write an email in the YPF design and send it to a Brevo list or typed-in addresses |
| `routes/gate.py` | Gate page: search, check in, undo, live count, welcome email, registering on the spot |
| `templates/` | The HTML pages |
| `public/` | CSS, JavaScript, `icons.svg` (line icons) and `img/` (YPF logo files), served directly by Vercel |
| `sql/schema.sql` | Creates the whole database from scratch |
| `scripts/create_admin.py` | Creates a login account. See [docs/FIRST_ADMIN.md](docs/FIRST_ADMIN.md) |
| `tests/` | Quick automatic checks (`python -m pytest`) |

### Pages

| Address | Who | What |
|---|---|---|
| `/login` | Admin, staff | Log in |
| `/admin/` | Admin, staff | Dashboard: totals, registrations per day, progress, link-to-arrival funnel, arrivals per half hour, latest registrations. Admins also see check-ins by staff, average time to register, things needing attention and the Brevo retry |
| `/admin/send` | Admin, staff | Search contacts, send links (one or many), add a guest by hand |
| `/admin/guests` | Admin, staff | Guest list with status filter and Resend |
| `/admin/members` | Admin, staff | Members list with search; click a member for their details and event history. Admins import/update members from a Brevo CSV or Excel (.xlsx) file, matched by email. Staff see phone numbers as the last 3 digits only and cannot import |
| `/account/password` | Admin, staff | Change your own password (forced after logging in with a one-time code) |
| `/admin/events` | Admin | Create and edit events (name, date, venue), choose the active event, set the Brevo list |
| `/admin/export.csv` | Admin | Download the full guest list with statuses (opens in Excel) |
| `/admin/print` | Admin | Printable guest list with tick boxes, the backup if the venue internet fails |
| `/admin/audit` | Admin | Every check-in and undo, with staff name and time |
| `/admin/users` | Admin | Create staff/admin accounts (the system gives a one-time code), switch them off, reset passwords |
| `/admin/email` | Admin | Bulk email: pick a sender, a ready-made or own message, a Brevo list and/or addresses; preview, test, send. A list is sent as a Brevo campaign (shows in Brevo's reports, unsubscribed people left out) |
| `/admin/feedback` | Admin | Feedback results: a summary of every multiple-choice question, each guest's answers, the form link to copy, and a CSV download |
| `/feedback` | Anyone with the link | The feedback form for the latest event that has taken place. Opens nothing else. One answer per email: sending again replaces it |
| `/gate/` | Admin, staff | Search by name, Check in, Undo, live count |
| `/gate/register` | Admin | Register a guest at the gate (unused link, or no ticket / no email) |
| `/register/<token>` | Guest | Registration form (only with a valid, unused link) |
| `/cron/daily` | Vercel only | Retries failed Brevo syncs once a day |
| `/cron/thanks` | Vercel only | Every morning at about 7 AM EAT: the thank-you email for an event held in the last 3 days |

---

## 1. Supabase (database)

1. Create a project at https://supabase.com. Remember the **database password** you choose.
   Pick a region and note it; you will choose the same region on Vercel (step 3.5).
2. Open **SQL Editor** → **New query**, paste the whole of `sql/schema.sql` and press **Run**.
   You should see "Success". (Run it only once, on an empty project.)
   - **Updating a database created earlier?** Run each file in `sql/migrations/` that you have not run yet,
     in number order, *before* deploying the code that needs it. They are safe to run twice.
3. Click **Connect** (top of the project) → choose **Transaction pooler**. Copy that connection string.
   It uses port **6543**. Replace `[YOUR-PASSWORD]` with your database password. This is your `DATABASE_URL`.
   Do **not** use the "Direct connection" string: it does not cope with Vercel's many short connections.

The app connects with the database password only. It does not use any Supabase API keys.

## 2. Brevo (emails and contacts)

1. **Sending domain:** Brevo → **Senders, Domains & Dedicated IPs** → **Domains** → add `ypfkenya.org`
   and add the DNS records Brevo shows (SPF, DKIM, DMARC) where ypfkenya.org's DNS is managed.
   Wait until Brevo shows the domain as **authenticated**. Without this, emails land in spam.
2. **Sender:** add a sender such as `events@ypfkenya.org`.
3. **API key:** Brevo → top-right menu → **SMTP & API** → **API Keys** → **Generate a new API key**.
   This is `BREVO_API_KEY`. Keep it out of chats and emails.
4. **Authorised IPs:** Brevo → **Security** → **Authorised IPs**. Turn IP blocking **off**.
   Vercel's addresses change all the time, so Brevo would otherwise refuse the app.
5. **Attendee list:** Brevo → **Contacts** → **Lists** → create "Annual Dinner 2026 Attendees".
   Note its **ID** number. You enter it on the app's Events page.
6. **Link email template:** Brevo → **Campaigns** → **Templates** → **New template**.
   - Set the sender, a subject such as `Your registration link for {{ params.EVENT }}`.
   - Write the message. You can use these placeholders:
     `{{ params.NAME }}`, `{{ params.LINK }}`, `{{ params.EVENT }}`, `{{ params.DATE }}`, `{{ params.VENUE }}`.
     Make a button whose link is `{{ params.LINK }}`.
   - Save and **activate** the template. Its number (ID) is `BREVO_LINK_TEMPLATE_ID`.
   - YPF can change the wording in Brevo at any time without touching the code.
7. **Welcome email template:** make a second template the same way, for the email guests get when they
   are checked in. Placeholders: `{{ params.NAME }}` and `{{ params.EVENT }}`.
   Its number is `BREVO_WELCOME_TEMPLATE_ID`. It is sent once per guest per event, never twice.

8. **Thank-you email template:** paste `docs/email-templates/thank-you.html` into a new template.
   Placeholders: `{{ params.NAME }}`, `{{ params.EVENT }}` and `{{ params.LINK }}` (the feedback form, with the
   guest's name and email filled in). Its number is `BREVO_THANKS_TEMPLATE_ID`. Every checked-in guest with an email
   gets it once, at about 7 AM the morning after the event (Vercel's free plan runs it some time between 7:00 and 7:59).
   An event that ended more than 3 days ago is never emailed, so adding the template late does not surprise anyone.

Free plan limit: 300 emails per day (links, welcome emails and Bulk email together).
The Bulk email page needs the API key to be allowed to manage campaigns (a full-access key is).

## 3. Vercel (hosting)

1. At https://vercel.com, **Add New → Project** and import the GitHub repo `CodeWithEbrah/YPF-REGISTRATION-SYSTEM`.
   Vercel detects Flask automatically. Leave the build settings as they are.
2. Before deploying, open **Environment Variables** and add every variable from the table below.
3. Deploy.
4. Every push to the `main` branch on GitHub deploys again automatically.
5. **Region:** Project → **Settings → Functions → Function Region**. Choose the region closest to your
   Supabase region (for example Supabase `eu-central-1` → Vercel `fra1`). This keeps every page fast.
6. If you change an environment variable later, go to **Deployments** → latest → **Redeploy**.

### Environment variables

| Name | What to put |
|---|---|
| `DATABASE_URL` | Supabase transaction pooler string (port 6543), with your password |
| `SECRET_KEY` | Long random string. Make one: `py -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `TOKEN_SECRET` | A *different* long random string. **Never change it after links are sent**, or all unused links break. |
| `BREVO_API_KEY` | Brevo API key |
| `BREVO_LINK_TEMPLATE_ID` | Number of the Brevo link email template |
| `BREVO_WELCOME_TEMPLATE_ID` | Number of the Brevo welcome email template |
| `BREVO_THANKS_TEMPLATE_ID` | Number of the Brevo thank-you email template (empty = none sent) |
| `BASE_URL` | `https://register.ypfkenya.org` |
| `CRON_SECRET` | Another random string (protects the daily Brevo retry) |

The same list, with comments, is in `.env.example`.

## 4. The subdomain register.ypfkenya.org

1. Vercel → your project → **Settings → Domains** → add `register.ypfkenya.org`.
2. Vercel shows a **CNAME** record (usually `cname.vercel-dns.com`).
3. Where ypfkenya.org's DNS is managed, add a record: type **CNAME**, name **register**, value as shown by Vercel.
4. Wait until Vercel shows the domain as valid (minutes to a few hours). HTTPS is set up automatically.
   The main website ypfkenya.org is not affected.

## 5. First admin account

See [docs/FIRST_ADMIN.md](docs/FIRST_ADMIN.md).

## 6. Running on your own computer

```
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        (then fill in .env; BASE_URL can be http://localhost:5000)
python app.py
```

Open http://localhost:5000. Your computer uses the same Supabase database, so use a **test event** (below).
To run the automatic checks: `pip install pytest` then `python -m pytest`.

## 7. Testing safely (test event)

1. On **Events**, create an event such as "TEST – Dinner rehearsal" and tick **This is a test event**.
   Leave the Brevo list empty, or use a separate test list.
2. Press **Make active**. Every admin page and guest page now shows a **TEST EVENT** banner.
3. Send links only to your own email addresses, and register through them.
4. When done, press **Make active** on the real event. Links for the test event stop working.
   Test tickets stay attached to the test event and never appear in the real event's list.

Registering through a test link creates a real Brevo contact for that email (yourself), so test with your own addresses.

## 8. Dry run with the team (about a week before the event)

1. Create a test event, make it active, and give every gate staff member their own account.
2. Send links to 5–10 test guests (team members' own emails). Each registers on their phone.
3. Staff log in on the laptops they will use at the gate. Check everyone in; try Undo; have two people check in the same guest at the same moment.
4. Confirm the welcome emails arrive once only, and look at the Check-in log.
5. Try "Register a guest on the spot" for someone with no email.
6. Download the CSV and print the guest list to check they look right.
7. Make the **real** event active again. Print a fresh guest list on the morning of the event.

## 9. How the important rules are enforced

- **One ticket per guest per event:** a unique rule in the database on (event, email).
- **Link used once:** registration only succeeds while the ticket's `registered_at` is empty. That check runs inside the database, so two submissions at the same moment cannot both win.
- **No duplicate people:** phone and email are each unique in `attendees`. A phone already owned by someone with another email is refused with a friendly message.
- **Tokens:** a 256-bit token calculated from the ticket id with `TOKEN_SECRET`. The database stores only its SHA-256 hash, so a database leak exposes no working link. Because the token can be recalculated, **Resend** sends the exact same link.
- **Guessing:** more than 20 wrong links from one IP in 10 minutes are blocked for that window. Wrong passwords are limited to 10.
- **Brevo down:** the registration is saved first. If Brevo fails, the guest still sees success, and the admin page lists them with the error. A **Retry** button and a daily job (06:00 EAT) try again.
- **Times:** stored in UTC and always shown in East Africa Time.
- **One check-in wins:** check-in only succeeds while the ticket's status is `registered`, checked inside the database. A second staff member clicking at the same moment sees "Already checked in by … at …".
- **Welcome email once:** the ticket's `welcome_sent_at` is claimed before sending, so an undo and repeat check-in never sends a second email. If Brevo fails, the check-in still succeeds; the failure is written to Vercel's Runtime Logs and the claim is released.
- **Audit log:** every check-in and undo is written to `checkin_log`, which the database refuses to edit or delete.
- **Switched-off accounts** stop working on their next click, even if they are still logged in.
- **Browser protections:** every page sends a strict Content-Security-Policy (only the site's own scripts can run, so there is no inline JavaScript in the templates), refuses to be shown inside other sites, never sends the private link address to other websites, and tells the browser not to keep pages after logout (`no-store`).
- **Login:** wrong email and wrong password take the same time to reject, so nobody can discover which emails have accounts.

## 10. Speed

- `vercel.json` runs the app in Paris (`cdg1`), next to the Supabase database (`eu-west-3`). If you ever move the database to another region, change `regions` to the Vercel region closest to it.
- Database connections are kept open between requests (`psycopg-pool`) instead of reconnecting for every page.
- CSS and JavaScript are cached by browsers for a year; each deploy changes their address (`?v=...`), so updates still arrive at once.

The Vercel free (Hobby) plan allows the automatic retry only once a day. On Vercel Pro you could make it hourly by changing `schedule` in `vercel.json` to `0 * * * *`.
