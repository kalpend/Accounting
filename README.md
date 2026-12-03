# Ledger: a web accounting system in the style of Sage 300

The app has these modules: **General Ledger, Accounts Payable, Accounts Receivable, Job Cost and Bank**.
They sit on top of the shared login and grant-only access rights, and the app comes with training data.

| Layer | Tech |
|---|---|
| Database | PostgreSQL 16 (money is `NUMERIC(19,4)`) |
| API | Python 3.12+, FastAPI, SQLAlchemy 2, Argon2 passwords, JWT sessions |
| Web | React 18 + Vite, served by the API |

---

## Put it online (Render, about 10 minutes)

1. Create a **GitHub** repository and push this folder to it:
   ```bash
   cd ledger-app
   git init && git add . && git commit -m "Ledger"
   git branch -M main
   git remote add origin https://github.com/<you>/ledger.git
   git push -u origin main
   ```
2. Sign in at **render.com** with GitHub. Choose **New → Blueprint**, pick the repository and click **Apply**.
   Render reads `render.yaml` and creates the database and the web service.
3. Wait for the first deploy (around 5–8 minutes, since it builds the Docker image). Then open the URL Render shows,
   such as `https://ledger-xxxx.onrender.com`. The training data loads automatically on first start.

Free-plan notes: the web service sleeps when idle, so the first visit after a break takes about a minute.
The free database is deleted after 30 days; pick a paid database plan in `render.yaml` to keep it.
**To reset the training data**, delete the `ledger-db` database in Render and click *Sync* on the Blueprint.
That creates a fresh database, and the app reseeds it on its next start.

## Run it on your own computer

```bash
docker compose up --build          # then open http://localhost:8000
```

Or without Docker, with PostgreSQL running locally (user, password and database all `ledger`):

```bash
cd backend && pip install -r requirements.txt
python -m app.seed --reset          # create tables + load training data
uvicorn app.main:app --reload       # http://localhost:8000 (after `npm run build` in frontend/)
cd ../frontend && npm install && npm run dev   # or a live-reload UI on :5173
```

---

## Training logins

The password for every user is `Train2026!`.

| User | Groups | What they can do |
|---|---|---|
| `admin` | Administrators | Everything, including users, groups and rights |
| `jlee` | Accountants | Post in every module, lock periods, reconcile the bank |
| `mgarcia` | GL Clerks | Enter journal entries; **can't post** |
| `kwilliams` | AP Clerks | Vendors, AP invoices and payments; **can't post** |
| `dbrown` | AR Clerks | Customers, AR invoices and receipts; **can't post** |
| `rsmith` | Project Managers | Jobs and budgets, charge job costs, job profit report |
| `spatel` | GL Clerks + Report Viewers | Shows rights from two groups adding up |
| `tnguyen` | Auditors | View and print everything, change nothing |

The **Forgot password** link works. Reset emails appear on the *training mailbox* page linked from the sign-in screen.

## What's in the training data (Gator Supply Co., fiscal year 2026)

- **GL:** a chart of accounts with department segments, 11 months of posted history, and periods 1–10 locked.
  There are three practice batches (one ready to post, one out of balance, one dated in a locked period).
- **AP:** 6 vendors and 11 posted invoices and credit notes, with balances in every aging bucket, including one over 90 days.
  There are 4 posted payments, and draft invoice **LL-5832** is waiting to be posted.
- **AR:** 5 customers with progress billings on jobs and product sales. There are 3 receipts, a credit note,
  and a draft progress billing for Oakline waiting to be posted.
- **Job Cost:** 4 cost codes and 3 jobs with budgets, plus costs from AP invoices and crew labor and billings from AR.
  J-1002 is under-billed, which is useful for explaining WIP.
- **Bank:** Operating and Payroll accounts, monthly fees and a payroll transfer. August–September is already reconciled.

## Exercises

1. **AP cycle.** As `kwilliams`, open draft invoice LL-5832; there's no Post button. As `jlee`, post it.
   Then, as `kwilliams`, create a payment to Gulf Electric for GE-118 (click **Full**) and save it. As `jlee`, post it.
   A check number is assigned, and the payment appears in the Bank Register and in GL batches (source `AP-PY`).
2. **Credit notes.** Pay Southern Steel by applying SS-20931 and the −1,200.00 credit SS-CR-301 together.
3. **AR and jobs.** As `jlee`, post the Oakline progress billing. Then open *Job Profitability & WIP* and watch J-1002's billed amount and over/under billing change.
4. **Job cost.** As `rsmith`, charge 1,500.00 of labor to J-1003, then check the budget bars.
5. **Bank reconciliation.** As `jlee`, reconcile OPER with statement date **2026-11-30** and ending balance **206,550.00**.
   Tick everything up to Nov 30 *except* the Nov 15 Gulf Electric ACH (ACH-1115), which is still outstanding.
6. **GL.** Fix the unbalanced training batch as `mgarcia`, then post it as `jlee`. Try the locked-period batch, too.
7. **Rights.** As `admin`, give **AP Clerks** the *post* right on AP Invoices. Kim can post on her next click.
   Remove the right again and check the Audit Log.
8. **Security.** Fail a password 5 times to lock the account, then unlock it as `admin` or use Forgot password.

---

## How it fits together

| Transaction | GL entry when posted | Also updates |
|---|---|---|
| AP invoice | Dr expense / job cost lines, Cr 2000 AP control | Job costs (lines with a job + cost code) |
| AP payment | Dr 2000 AP, Cr bank's cash account | Invoice balances, bank register, next check no. |
| AR invoice | Dr 1200 AR control, Cr revenue lines | Job billings (lines with a job) |
| AR receipt | Dr bank's cash account, Cr 1200 AR | Invoice balances, bank register |
| Job cost entry | Dr 5100-300 Job Costs, Cr 2100 (or chosen account) | Job costs |
| Bank entry / transfer | Cash vs chosen account / cash vs cash | Bank register |

Every subledger posting creates and posts a GL batch inside the **same database transaction**, through the
same posting code as manual journal entries. Locked periods, balancing and immutability therefore apply everywhere.
Credit notes carry a negative balance and can be applied in a payment as a negative amount.

**Access rights** are grant-only: a user holds every right that any of their groups grants. Each right is one
operation on one screen (e.g. `AP_PAYMENTS:post`). The API checks rights on every request, and the menu
only shows what the user can open. The screens are listed in `backend/app/catalog.py`.

**Built into PostgreSQL:** posted GL transactions can't be updated or deleted (a trigger), every posted entry must
balance (a deferred constraint trigger), and amounts are one-sided and non-negative (check constraints).

**Job WIP** uses the cost-to-cost method:

- % complete = cost to date ÷ budgeted cost
- earned revenue = contract × % complete
- over/(under) billed = billed − earned

**Bank reconciliation:** the last reconciled balance plus the ticked transactions must equal the statement balance before it can be saved.

## Tests

```bash
cd backend && python -m pytest -q     # 13 tests; they reload the training data first
```

## Code layout

```
backend/app/
  models.py         all tables + database rules
  security.py       passwords, sessions, rights checks, audit
  catalog.py        screens & operations that rights are granted on
  posting.py        GL validation/posting + post_journal() used by every module
  routers/          auth, admin, gl, subledger (AP+AR), jobcost, bank
  seed.py, seed_modules.py   training data
frontend/src/pages/ authPages, glPages, subledgerPages (AP+AR), jcBankPages, adminPages
render.yaml         Render deployment
```

## Before real (non-training) use

- Set `DEV_MAILBOX=false` and configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` and `MAIL_FROM`.
  Also set `SEED_ON_START=false` on a fresh database and create real users.
- Use a paid database plan with backups, and add Alembic migrations before the schema changes with live data.
- Still to build: year-end close, financial statements, 1099 printing, check printing, recurring entries, multicurrency.
