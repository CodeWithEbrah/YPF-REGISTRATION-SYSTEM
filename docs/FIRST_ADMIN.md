# Creating the first admin account

Accounts are created from your own computer with a small script. Nobody can sign up through the website.

**You need:** the project on your computer, Python installed, and the database already created
(`sql/schema.sql` run in Supabase).

1. Open a terminal in the project folder.
2. One-time setup (skip if you already did it):
   ```
   py -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. Make sure a file called `.env` exists in the project folder with `DATABASE_URL` filled in
   (copy `.env.example` to `.env` and fill it in).
4. Run:
   ```
   python scripts/create_admin.py
   ```
5. Answer the questions: full name, email, role (press Enter for **admin**), and a password of at least
   10 characters. The password stays hidden while you type it.
6. You should see `Done. ... can now log in as admin.` Go to https://register.ypfkenya.org/login and log in.

## Other uses of the same script

- **Gate staff account:** run it again and type `staff` as the role. Staff can only use the check-in page (Phase 2).
- **Forgotten password:** run it again with the same email. The password, name and role are replaced.
