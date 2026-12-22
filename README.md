# StockPilot: an AI purchasing manager for restaurants

StockPilot does the daily buying work of a small restaurant's kitchen manager. It forecasts demand, orders from suppliers, and handles what goes wrong: a supplier that cannot deliver, or an invoice that charges too much.

**The demo story:** PrimeMeats replies *"Sorry, no chicken tomorrow."* StockPilot works out that this puts about $238 of sales at risk. It emails the other suppliers for prices, follows up when one forgets to give a price, picks the cheapest offer and asks the manager to approve it. Once approved, it emails the new order and updates the delivery calendar. When PrimeMeats later bills for the chicken it never delivered, StockPilot catches it and drafts the claim.

## What it does

| | Feature | How |
|---|---|---|
| 1 | **Demand forecast** | Sales per dish from the same weekday over recent weeks, adjusted for heat and holidays it learned from history, then turned into ingredients through the recipes. Tested on past days: 10.9% error against 21.7% for "same as last week" (on simulated data). |
| 2 | **Daily orders** | One order per supplier, rounded up to whole packs, with the reason for every quantity. Orders of $50 or less are approved automatically; larger ones wait for the manager. |
| 3 | **Supplier recovery agent** | Reads supplier replies, opens a problem for each missing item, estimates the revenue at risk, asks the other suppliers for prices, follows up once if a price is missing, and recommends the cheapest offer. |
| 4 | **Invoice check** | Reads an invoice (pasted text, photo or PDF), compares it with what was ordered and what could arrive, adds up the overcharge, and lets the manager send a claim email. |
| 5 | **Gmail and Calendar** | Sends orders and price requests from your Gmail, reads replies only in threads StockPilot started, and keeps one delivery event per order up to date. |
| 6 | **Runs on its own** | Syncs email and calendar every minute and plans orders every morning. If suppliers stay silent, it decides with the offers it has after 30 minutes. |
| 7 | **Dashboard** | Problems, orders, invoices, forecast, emails, and the agent's own activity with "Run now" buttons. |

## How it is built

```mermaid
flowchart LR
  UI[React dashboard<br/>localhost:5173] -->|/api| API[FastAPI backend<br/>localhost:8010]
  SCHED[Scheduler<br/>every minute + 07:00] --> API
  API --> DB[(SQLite)]
  API --> GEM[Gemini<br/>reads emails and invoices]
  API --> WX[Open-Meteo<br/>weather]
  API --> GM[Gmail API]
  API --> CAL[Google Calendar API]
  GM <--> SUP[Suppliers' inboxes]
```

**The key design rule: the AI only reads, and Python decides.** Gemini turns messy text (emails, invoices) into structured facts, and plain tested Python makes every decision about money. This makes the agent:

- **Safe against prompt injection.** Emails and invoices are marked as data. Gemini can only name items we actually ordered, and must quote the email's own words as proof, which Python checks.
- **Predictable.** Forecasts, quantities, choosing the cheapest offer and overcharges are exact calculations you can test.
- **Careful with money.** Replacement orders and claims always wait for the manager. Offers without a price are never accepted.
- **Reliable.**
  - Emails are saved before Gemini reads them, and are retried if Gemini fails.
  - Each Gmail message is handled once, and a send is never repeated.
  - Calendar events use an id chosen in advance, so a retry updates the event instead of duplicating it.

| Layer | Tools |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, TanStack Query |
| Backend | Python, FastAPI, SQLModel with SQLite, APScheduler |
| AI | Gemini (free tier), structured JSON output |
| Free APIs | Gmail, Google Calendar, Open-Meteo |

## Run it locally

**You need:** Python 3.12+, Node 20+, a Google account with 2-step verification, and a free Gemini key from https://aistudio.google.com/apikey.

### 1. Backend
```powershell
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env          # then fill in GEMINI_API_KEY and DEMO_INBOX
.venv\Scripts\python check_gemini.py   # optional: checks your Gemini key
.venv\Scripts\python -m app.seed       # demo restaurant with 120 days of simulated sales
```

On macOS or Linux, use `.venv/bin/python` instead of `.venv\Scripts\python`.

### 2. Google (one time, for real emails and calendar)
1. Create a Google Cloud project, without billing, and enable the **Gmail API** and **Google Calendar API**.
2. Under **Google Auth Platform**, create the consent screen: audience **External**, status **Testing**, with your Gmail as a **test user**.
3. Create an OAuth client of type **Desktop app**, download the JSON, and save it as `backend/credentials.json`.
4. Run `.venv\Scripts\python -m app.google_login` and allow access. This saves `backend/token.json`. In testing mode the login lasts about 7 days.

With `DEMO_INBOX=you@gmail.com`, the suppliers become `you+primemeats@gmail.com` and so on. **Every email lands in your own inbox**, and you play the suppliers by replying. Without Google, everything still works, and you can play the suppliers with the dashboard's "Pretend to be a supplier" form.

### 3. Start
```powershell
# terminal 1 (backend)
.venv\Scripts\python -m uvicorn app.main:app --reload --port 8010
# terminal 2 (frontend)
cd frontend
npm install
npm run dev
```
Open http://localhost:5173. The API documentation is at http://localhost:8010/docs.

## Demo script
1. **Plan tomorrow's orders.** CityWholesale and FreshFarm are approved automatically. **Approve** PrimeMeats ($109.50).
2. Wait a minute, or click **Sync now**. Three order emails arrive in Gmail, and three delivery events appear in Google Calendar.
3. In Gmail, reply to the PrimeMeats order: *"Sorry, no chicken tomorrow."* After the next sync, the problem card shows the sales at risk, and price requests go to FreshFarm and CityWholesale.
4. Reply to the price requests, for example *"Yes we can deliver"* (StockPilot asks for the price), then *"7.20 a kilo"*, and *"Sorry, none left"* from the other. StockPilot recommends the cheapest offer.
5. **Approve** the replacement. It is emailed, the PrimeMeats calendar event now says the chicken is not coming, and the order shows the expected total.
6. On the PrimeMeats order, click **Check the invoice**, then **Use an example invoice** (or paste or photograph your own), then **Check invoice**. Send the claim if you want.

## Tests
```powershell
cd backend
.venv\Scripts\python -m pytest -q
```
59 tests cover the forecast, orders and approval rules, the recovery agent, Gmail and Calendar sync, the jobs, and the invoice check. They use fakes for Gemini, Gmail and Calendar, so they are fast, free and need no keys. The dashboard is type-checked with `npm run build`.

## Project layout
```
backend/app/
  forecast.py   demand forecast and accuracy backtest (plain maths)
  planning.py   loads history and runs the forecast for a day
  orders.py     daily orders, approval rules, order emails, expected totals
  recovery.py   the supplier recovery agent
  invoices.py   the invoice check and claim emails
  ai.py         the only code that talks to Gemini (reading, never deciding)
  google_api.py Gmail and Calendar, login
  sync.py       sends emails, reads replies, updates the calendar, closes slow price requests
  jobs.py       background jobs and scheduler
  main.py       the web API
  models.py     database tables
  seed.py       demo restaurant
frontend/src/
  api.ts, queries.ts   all backend calls, auto-refresh
  components/          order, problem, invoice, agent and forecast views
```

## Trade-offs and next steps
These were deliberate choices for a one-day build, each with a clear path to production:

| Now | Why | Next |
|---|---|---|
| Runs locally, single user, no login | Simple to run and review | Accounts per restaurant, roles, cloud hosting (Cloud Run, Cloud Scheduler) |
| SQLite | No database server needed | PostgreSQL |
| Simulated sales history | No real restaurant data available | Point-of-sale integration (for example, the Square sandbox) |
| Stock is not reduced by deliveries and sales | Kept scope on the agent | Stock counts after delivery and from the point-of-sale |
| Gmail checked every minute | Works without a public URL | Gmail push notifications |
| Google app in "Testing" mode | No Google review needed for a demo | A verified OAuth app |
| The revenue-at-risk figure assumes the shortage hits every dish evenly | Simple and explainable | Prioritise the most profitable dishes |

Never commit `backend/.env`, `backend/credentials.json` or `backend/token.json`. They are listed in `.gitignore`.
