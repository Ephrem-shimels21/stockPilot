# StockPilot: an AI Purchasing Manager for Restaurants

**Solution design, version 2 (updated after review)** · Prepared by **Ephrem Shimels** · December 22, 2026

**Role:** Restaurant purchasing & inventory manager · **Industry:** Independent restaurants and cafés

> **What changed since version 1:** the review asked for more depth than the basic order loop. Version 2 adds the hard parts of the job:
>
> - an agent that **recovers from supplier failures**,
> - **recipe-based forecasting** with a measured accuracy,
> - **invoice checking** that catches overcharges,
> - real **Gmail and Calendar** actions, with the agent working **on its own schedule**.

---

## 1. The role and why I chose it

### The problem
Every night someone in a small restaurant (usually the owner or head chef) works out what to order and texts or calls suppliers. Ordering is the easy part; the expensive part is **what goes wrong**:

- A supplier can't deliver, and dishes come off the menu.
- Too much is ordered, and food is wasted.
- An invoice quietly charges more than agreed.

Nobody has time to handle these carefully at 11 pm.

### Why this role
- **Clear value.** Food is a restaurant's largest variable cost (about 30% of revenue). One missed chicken delivery in our demo puts about **$238 of sales** at risk, and one invoice check finds **$70 of overcharges**.
- **Specific and different.** One role in one industry, with physical, time-critical work, unlike the office roles most AI agents target.
- **Real actions with free APIs.** The agent emails suppliers, reads their replies, books deliveries in a calendar, and acts on a schedule.
- **Better than a tired human.** It never forgets to follow up, compares every offer and every invoice line, and explains every number. The manager still approves spending.

---

## 2. Research & breakdown

### 2.1 What the role involves
| # | Function | What it means |
|---|---|---|
| F1 | Stock & sales tracking | Know what was sold and what is left |
| F2 | **Demand forecasting** | Estimate tomorrow's usage (weekday, weather, holidays, recipes) |
| F3 | **Order planning** | Order = need + safety stock − stock, per supplier, in whole packs |
| F4 | **Sending orders** | Send each supplier its order, with approval for large amounts |
| F5 | **Delivery scheduling** | Know what arrives when |
| F6 | **Supplier problems** | Handle "out of stock" replies: find alternatives, compare, replace |
| F7 | **Invoice checking** | Compare invoices with orders; catch overcharges |
| F8 | Waste & expiry | Log waste; use items before they expire |
| F9 | Reporting | Weekly spend, waste, price trends |

**Dependency chain:** F1 → F2 → F3 → F4 → F5, then F6 and F7 act on the sent orders.

### 2.2 Prioritisation
| Function | Impact | Decision |
|---|---|---|
| F2–F5 (the daily loop) | High: the nightly task | **Built** |
| F6 Supplier problems | Very high: lost sales and stress, hard to do well by hand | **Built (the core agent)** |
| F7 Invoice checking | High: money recovered directly | **Built** |
| F1 Stock updates, F8, F9 | Medium | Not included in this version |

---

## 3. Features

| # | Feature | Where |
|---|---|---|
| 1 | Forecast per dish → ingredients through recipes, with an accuracy backtest and "what if it is 33°C?" | Dashboard (Forecast tab) |
| 2 | Daily orders with a reason for each quantity; orders of $50 or less approved automatically | Dashboard, scheduler |
| 3 | Supplier recovery agent: impact, price requests, follow-ups, best offer, replacement order | Gmail + dashboard |
| 4 | Invoice check from text, photo or PDF, with a claim email | Dashboard |
| 5 | Orders emailed from Gmail; replies read by thread; delivery events kept up to date | Gmail, Calendar |
| 6 | Proactive jobs: sync every minute, plan every morning, decide when suppliers are slow | Scheduler |

The system is **single-user and runs locally** (see section 8).

---

## 4. Workflows

### Workflow 1: Morning plan (automatic, 07:00)
1. Forecast tomorrow's sales per dish:
    - start from the same weekday in recent weeks,
    - apply heat and holiday effects learned from history,
    - include tomorrow's weather from Open-Meteo.
2. Convert to ingredients with the recipes, then compute orders per supplier in whole packs.
3. Orders of **$50 or less** are approved by rule; larger ones wait on the dashboard.
4. Approved orders are emailed to suppliers and added to Google Calendar by the next sync.

### Workflow 2: A supplier cannot deliver (the core agent)
1. PrimeMeats replies in the order's Gmail thread: *"Sorry, no chicken tomorrow."*
2. **Gemini reads** the reply and lists the missing items, **quoting the email as proof**; Python checks the quote.
3. **Python estimates the impact:** *"Without it we can cover 39% of the chicken needed on Wednesday. At risk: about 12 chicken burgers and 11 chicken salads ($238)."*
4. **Price requests** go to every other supplier of chicken. The delivery event is updated: *"Not coming: 10 kg Chicken."*
5. **Gemini reads each answer.** A "yes" without a price gets **one follow-up** asking for the price.
6. When everyone has answered, or after **30 minutes**, or when the manager clicks **Decide now**, Python **chooses the cheapest offer** and prepares a replacement order.
7. The manager **approves** it. It is emailed, and the calendar shows the replacement.

### Workflow 3: Invoice check
1. The manager pastes, photographs or uploads the supplier's invoice.
2. **Gemini reads** it into lines (item, quantity, price).
3. **Python compares** the lines with the order *and* what could arrive:
    - items billed but never delivered,
    - higher prices,
    - extra quantities,
    - items never ordered.
4. The manager sees the overcharge and can send a **claim email** in the order's thread.

---

## 5. Architecture (runs locally)

```mermaid
flowchart LR
  Manager[Manager]
  UI[React dashboard<br/>localhost:5173]
  API[Python FastAPI backend<br/>localhost:8010]
  SCH[APScheduler<br/>every minute + 07:00]
  DB[(SQLite)]
  GEM[Gemini API]
  GM[Gmail API]
  CAL[Google Calendar API]
  WX[Open-Meteo]
  Supplier[Supplier inboxes]

  Manager <--> UI <--> API
  SCH --> API
  API --> DB
  API --> GEM
  API --> WX
  API --> CAL
  API <--> GM <--> Supplier
```

### Frontend
- **React + TypeScript + Vite + Tailwind**, with TanStack Query (refreshes every 4 seconds, so changes made by the agent appear on their own).
- **Today:** summary, supplier problems with offers and replacements, orders with Approve/Reject, invoice checks, and the agent panel (connections, last runs, "Run now").
- **Forecast:** predictions with reasons, ingredients needed, accuracy, and a what-if box.
- **Emails:** every email in and out with its status.

### Backend
- **Python + FastAPI + SQLModel (SQLite) + APScheduler.**
- **Modules:**
    - `forecast` (maths)
    - `orders` (planning, approval rules, order emails)
    - `recovery` (the agent)
    - `invoices`
    - `ai` (the only Gemini code)
    - `google_api`
    - `sync`
    - `jobs`
- **Tables:**
    - `PurchaseOrder`/`OrderLine`
    - `Incident`/`Quote` (supplier problems and offers)
    - `SupplierMessage` (every email, with Gmail id and thread)
    - `Invoice`
    - `JobRun` (agent activity)

### Forecast (plain Python, not AI)

```
usage = recent average for the same weekday (effects removed) x heat effect x holiday effect
order = need + safety stock - stock   (rounded up to whole packs)
```

Effects are learned per dish from history. The backtest over the last 28 days has a **10.9% error, compared with 21.7%** for "same as last week" (on simulated data).

---

## 6. Third-party APIs (all free)

| API | Used for |
|---|---|
| **Gemini** (Google AI Studio, free tier) | Reading supplier emails and invoices (text, photo, PDF) into structured JSON |
| **Gmail API** | Sending orders, price requests and claims; reading replies in StockPilot's threads only |
| **Google Calendar API** | One delivery event per approved order, updated when a delivery changes |
| **Open-Meteo** | Tomorrow's temperature for the forecast (no key needed) |

Gemini use is small: **one call per supplier reply or invoice**. Each email is read once, then the result is stored.

---

## 7. How the agent stays safe and reliable

**The AI only reads, and Python decides.** All money decisions are plain rules that can be tested.

- **Prompt injection:**
    - Emails and invoices are marked as data.
    - Gemini can only name items we ordered.
    - Each claimed problem must quote the email, and Python checks the quote exists.
- **Money:**
    - Replacement orders and claims always need the manager.
    - Offers without a price are never accepted.
    - Large daily orders wait for approval.
- **Reliability:**
    - Every email is saved before processing and retried if Gemini fails.
    - Each Gmail message is handled once, and a send is never repeated.
    - Calendar events use a pre-chosen id, so retries update instead of duplicating.
    - Jobs cannot overlap.
- **Transparency:**
    - Every order line explains its quantity.
    - Every problem shows its impact.
    - Every job run is logged on the dashboard.
- **Testing:** 59 automated tests with fakes for Gemini, Gmail and Calendar.

---

## 8. Assumptions & trade-offs

| Decision | Why | In production |
|---|---|---|
| Runs locally, single user, no login | Simple to run and review | Accounts per restaurant, roles, Cloud Run + Cloud Scheduler |
| SQLite | No database server | PostgreSQL |
| Simulated sales history | No real restaurant data | Point-of-sale integration |
| Stock not reduced by deliveries and sales | Focus on the agent | Counts after delivery and from the point-of-sale |
| Gmail checked every minute | No public URL needed | Gmail push notifications |
| Demo suppliers are `+alias` addresses of one inbox | One person can play every supplier | Real supplier addresses |
| Google app in Testing mode | No review needed for a demo | A verified OAuth app |
| Revenue at risk spread evenly over dishes | Simple and explainable | Prioritise the most profitable dishes |

---

## 9. Demo
1. Plan orders, then approve PrimeMeats. The orders arrive in Gmail and Calendar.
2. Reply *"no chicken"* in Gmail. StockPilot shows the $238 at risk and asks the other suppliers.
3. Reply to the price requests (one without a price, so StockPilot asks for it). StockPilot recommends the cheapest offer.
4. Approve the replacement. It is emailed, and the calendar is updated.
5. Check PrimeMeats' invoice. StockPilot catches chicken billed but never delivered, plus a price increase, and drafts the claim.

**Not included in this version:** stock updates (F1), waste & expiry (F8) and reporting (F9).
