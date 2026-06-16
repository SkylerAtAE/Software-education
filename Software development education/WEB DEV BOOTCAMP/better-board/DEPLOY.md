# Deploying Better Board (so friends can use it)

This guide uses **PythonAnywhere** — a free, beginner-friendly host that keeps
your SQLite database between restarts. Once it's live, your friends just visit
the URL and **register their own accounts** (each new account automatically gets
its own personal team; from there anyone can create teams and invite others).

Total time: ~20–30 minutes the first time.

---

## Step 1 — Create a free account
1. Go to https://www.pythonanywhere.com and click **Pricing & signup → Create a Beginner account** (free).
2. Pick a username — it becomes your URL: `https://YOURNAME.pythonanywhere.com`.

## Step 2 — Get your code onto PythonAnywhere
The easiest reliable way is via GitHub. If your project isn't on GitHub yet, the
quickest alternative is uploading a zip — both options below.

### Option A — from GitHub (recommended)
1. On PythonAnywhere, open a **Bash console** (Consoles → Bash).
2. Clone your repo:
   ```bash
   git clone https://github.com/YOURNAME/YOURREPO.git better-board
   ```
   (If the board lives in a subfolder, clone the repo and note the path to the
   folder that contains `app.py`.)

### Option B — upload a zip
1. On your PC, zip the `better-board` folder (the one with `app.py`).
2. On PythonAnywhere: **Files** → upload the zip into your home directory.
3. In a **Bash console**: `unzip better-board.zip`

> Do **not** upload `board.db`, `.secret_key`, or the `venv/` folder — fresh ones
> are created on the server. (Your `.gitignore` already excludes them.)

## Step 3 — Install Flask on the server
In the Bash console, from your project folder:
```bash
cd ~/better-board
pip3 install --user flask
```

## Step 4 — Create the web app
1. Go to the **Web** tab → **Add a new web app** → **Next**.
2. Choose **Manual configuration** (NOT the "Flask" quickstart) → pick **Python 3.10** (or whatever 3.x is offered) → **Next**.

## Step 5 — Point it at your app
1. Still on the **Web** tab, find the **Code** section and click the **WSGI configuration file** link (something like `/var/www/YOURNAME_pythonanywhere_com_wsgi.py`).
2. **Delete everything** in that file and replace it with:
   ```python
   import os
   import sys

   # Path to the folder that contains app.py
   project_home = "/home/YOURNAME/better-board"
   if project_home not in sys.path:
       sys.path.insert(0, project_home)

   # Mark this as a production environment (enables secure cookies)
   os.environ["PRODUCTION"] = "1"
   # A long random value — generate one and paste it here (see note below)
   os.environ["SECRET_KEY"] = "PASTE_A_LONG_RANDOM_STRING_HERE"

   from app import app as application
   ```
3. Replace `YOURNAME` with your PythonAnywhere username.
4. For `SECRET_KEY`, generate a value by running this in the Bash console and pasting the output:
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
5. **Save** the file.

## Step 6 — Go live
1. Back on the **Web** tab, click the big green **Reload** button.
2. Visit `https://YOURNAME.pythonanywhere.com` — you should see the login page.
3. Register an account and you're in. Send the URL to your friends!

---

## Updating the site later
When you change the code:
1. In a Bash console: `cd ~/better-board && git pull` (or re-upload changed files).
2. **Web** tab → **Reload**.

Your `board.db` (all users, teams, and cards) is left untouched by updates.

---

## Troubleshooting
- **"Something went wrong" / error page:** open the **Error log** link on the Web
  tab — the bottom of that file shows the Python traceback. Paste it to me.
- **CSS/JS not updating:** hard-refresh the browser (`Ctrl+Shift+R`).
- **Friends can't register:** make sure you sent the `https://` URL, and that the
  web app shows as running (green) on the Web tab.

---

## Using a different host instead?
Hosts like Render or Railway run your app with **gunicorn** rather than a WSGI
file. For those you'd:
1. Add `gunicorn` to `requirements.txt`.
2. Set the start command to: `gunicorn app:app`
3. Set environment variables `PRODUCTION=1` and a `SECRET_KEY`.

⚠️ Important caveat: on those hosts the filesystem is often **ephemeral**, so the
SQLite `board.db` can be wiped on every restart/redeploy (losing all accounts and
cards) unless you attach a persistent disk or switch to a hosted database. This is
exactly why PythonAnywhere (persistent files) is the easier choice for now.
