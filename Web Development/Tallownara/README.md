# Tallownara

Landing page for a tallow skincare brand, in English and Indonesian, with an admin panel for managing products and reviews.

**Stack:** React 19 and Vite (landing page), Flask (API and admin panel), PostgreSQL

## Run locally

You need Python 3.11+, Node.js 20+ and a running PostgreSQL server.

1. Install the dependencies and build the landing page:

   ```bash
   pip install -r requirements.txt
   cd frontend
   npm install
   npm run build
   cd ..
   ```

2. Set your PostgreSQL password, and choose a password for the admin panel:

   ```bash
   # macOS, Linux, Git Bash
   export DB_PASSWORD="your-postgres-password"
   export ADMIN_PASSWORD="choose-a-password"
   ```

   ```powershell
   # Windows PowerShell
   $env:DB_PASSWORD = "your-postgres-password"
   $env:ADMIN_PASSWORD = "choose-a-password"
   ```

   The other settings are listed in [.env.example](.env.example).

3. Start the server. It creates the `tallownara` database if it does not exist.

   ```bash
   python server.py
   ```

The landing page is at http://localhost:5000 and the admin panel at http://localhost:5000/admin. The first username is `admin`.

`ADMIN_PASSWORD` is only used when the first admin user is created. After that, change the password from the admin panel.

## Deploy

[render.yaml](render.yaml) describes the web service and database for Render. Render generates `SECRET_KEY` and `ADMIN_PASSWORD`; both are shown under the service's environment settings.
