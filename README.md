# Personal Finances · Google Sheets Live Dashboard

Local web dashboard running in Docker that reads from and writes directly to your Google Sheets spreadsheet (`Витрати_2026_Оновлений_Аналіз`) as a live database.

## Quick Start (Docker)

```bash
docker compose up -d --build
```

Open **http://localhost:8085** in your browser.

> Without Google credentials, the app starts in **Demo Mode** (in-memory) so you can inspect the UI immediately.

The last date selected in the expense form is remembered in the browser, even if you don't save the expense. Use **+1 день** next to the date to advance it by one day.

## Connect Live Google Sheets DB

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create (or select) a project.
2. Enable **Google Sheets API**.
3. Go to **IAM & Admin → Service Accounts**, create a Service Account, and generate a **JSON key**.
4. Save the downloaded JSON key as:
   ```text
   ./credentials/service_account.json
   ```
5. Open your Google Sheet (`Витрати_2026_Оновлений_Аналіз`), click **Share**, and add the service account's `client_email` (found inside `service_account.json`) with **Editor** access.
6. Restart the container:
   ```bash
   docker compose restart
   ```
   The header badge will switch from **Demo Mode** to **Live Google Sheets DB**.

## Configuration

Copy `.env.example` to `.env` if you want to point to another spreadsheet or adjust cache TTL:

```env
SPREADSHEET_ID=1Birvf0w942Y7tSrDL6oqDQ_ggQZeYPNpHrGDOZu3N44
GOOGLE_CREDENTIALS_PATH=/app/credentials/service_account.json
CACHE_TTL_SECONDS=15
```
