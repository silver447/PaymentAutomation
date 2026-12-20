# CorpPayPayments

Scripts that drive the CorporatePAY (connectIPS) portal for **Divine Silver** and
**Emirates Gold**: one-off fund transfers, bulk transfers and salary payments,
from initiation through approval.

Every command runs from this project folder with the `corporatepay` environment
active:

```bash
cd ~/Desktop/PaymentAutomation
conda activate corporatepay
```

## Contents

- [CorpPayPayments](#corppaypayments)
  - [Contents](#contents)
  - [Files](#files)
  - [Setup](#setup)
    - [Env file settings](#env-file-settings)
  - [Which script do I use?](#which-script-do-i-use)
    - [Options every script accepts](#options-every-script-accepts)
  - [What every run does first](#what-every-run-does-first)
  - [Fund transfer — `fund_transfer.py`](#fund-transfer--fund_transferpy)
    - [Commands](#commands)
    - [Options](#options)
    - [Walkthrough](#walkthrough)
  - [Bulk transfer and salary payment — `bulk_transfer.py`](#bulk-transfer-and-salary-payment--bulk_transferpy)
    - [Commands](#commands-1)
    - [Options](#options-1)
    - [Walkthrough](#walkthrough-1)
  - [CSV and Google Sheet format](#csv-and-google-sheet-format)
  - [Screenshots and downloads](#screenshots-and-downloads)
  - [Tuning the scripts (waits, timeouts, defaults)](#tuning-the-scripts-waits-timeouts-defaults)
    - [Slow portal days — no code change](#slow-portal-days--no-code-change)
    - [`cp_common.py` — login and navigation (affects every script)](#cp_commonpy--login-and-navigation-affects-every-script)
    - [`fund_transfer.py`](#fund_transferpy)
    - [`bulk_transfer.py`](#bulk_transferpy)
    - [Example: a slow afternoon](#example-a-slow-afternoon)
  - [When something goes wrong](#when-something-goes-wrong)
  - [Safety](#safety)
  - [Older salary scripts](#older-salary-scripts)

---

## Files

| File                                      | Purpose                                                                                                                                        |
| ----------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `fund_transfer.py`                        | One recipient per transaction (max NPR 20,00,000), to a saved recipient or to details from a Google Sheet / CSV, then approval                 |
| `bulk_transfer.py`                        | **Bulk Transfer** or **Salary Payment**: one batch with many lines, one 2FA code approves it all; amounts over 20 lakh are split automatically |
| `cp_common.py`                            | Shared pieces: login, sidebar navigation, balance check, dropdowns, Google Sheets, screenshots, downloads                                      |
| `salary_initiate.py`, `salary_approve.py` | Older salary scripts, replaced by `bulk_transfer.py --payment salary` ([see below](#older-salary-scripts))                                     |
| `.env.divine`, `.env.emiratesgold`        | Credentials and settings for each account — private, never commit                                                                              |
| `BankCode.csv`                            | `code,bank name` lookup (no header row), used when a CSV has a `Bank Code` column                                                              |
| `test_payment.csv`                        | Default CSV — pressing Enter at the CSV prompt uses this file                                                                                  |
| `runs/`                                   | Screenshots taken when something fails                                                                                                         |
| `downloads/`                              | Files you download in the browser during a run (e.g. transaction details)                                                                      |

---

## Setup

```bash
conda activate corporatepay
pip install -r requirements.txt
```

Create `.env.divine` and `.env.emiratesgold` in this folder. If `.env.divine`
doesn't exist, choosing Divine Silver uses the old `.env` instead.

### Env file settings

| Setting                                                         | Needed for                | What it is                                                                                                                   |
| --------------------------------------------------------------- | ------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `CP_CORPORATE_CODE`                                             | everything                | Corporate code on the login page                                                                                             |
| `CP_INIT_USERNAME`, `CP_INIT_PASSWORD`, `CP_INIT_BANK_PASSWORD` | everything                | Initiator login                                                                                                              |
| `CP_APPR_USERNAME`, `CP_APPR_PASSWORD`, `CP_APPR_BANK_PASSWORD` | everything                | Approver login. **Same username as the initiator** (Divine Silver) → `bulk_transfer.py` approves in the same browser session |
| `CP_DEBTOR_ACCOUNT`                                             | optional                  | Account number to debit — only if the Debtor Account dropdown lists more than one                                            |
| `CP_TRANSFER_SHEET_ID`, `CP_TRANSFER_SHEET_RANGE`               | Google Sheet source       | Sheet with recipient rows (range defaults to `Sheet1!A1:E`)                                                                  |
| `CP_GOOGLE_CREDENTIALS`, `CP_SHEETS_TOKEN`                      | Google Sheet source       | Google OAuth client file and token (defaults `credentials.json`, `token_sheets.json`)                                        |
| `CP_HEAVY_TRAFFIC`                                              | optional                  | `1` = long waits for slow portal days (festivals, month end). See [Tuning](#tuning-the-scripts-waits-timeouts-defaults)      |
| `CP_SALARY_SHEET_ID`, `CP_SALARY_SHEET_RANGE`                   | older salary scripts only | Salary sheet for `salary_initiate.py`                                                                                        |

Example `.env.emiratesgold` (values are placeholders):

```ini
CP_CORPORATE_CODE=XXXXX
CP_INIT_USERNAME=Prachi000000
CP_INIT_PASSWORD=...
CP_INIT_BANK_PASSWORD=...
CP_APPR_USERNAME=Rit000000
CP_APPR_PASSWORD=...
CP_APPR_BANK_PASSWORD=...
CP_TRANSFER_SHEET_ID=1AbC...xyz
CP_HEAVY_TRAFFIC=0
```

---

## Which script do I use?

| I want to…                                                                                      | Use                                              |
| ----------------------------------------------------------------------------------------------- | ------------------------------------------------ |
| Pay one person (≤ 20 lakh), one transaction each                                                | `python fund_transfer.py`                        |
| Pay several people, or more than 20 lakh to one account, in **one** batch with **one** 2FA code | `python bulk_transfer.py` → `[1] Bulk Transfer`  |
| Pay salaries through the portal's Salary Payment page                                           | `python bulk_transfer.py` → `[2] Salary Payment` |
| Approve something already initiated                                                             | add `--approver-only` to the matching script     |
| Try something without sending money                                                             | add `--dry-run`                                  |

### Options every script accepts

| Option                                        | What it does                                        |
| --------------------------------------------- | --------------------------------------------------- |
| *(none)*                                      | Asks `[1] Divine Silver  [2] Emirates Gold`         |
| `--account divine` / `--account emiratesgold` | Picks the account without asking                    |
| `--env FILE`                                  | Loads a specific env file (relative to this folder) |
| `-h`, `--help`                                | Lists the script's options                          |

Use `--account` **or** `--env`, not both.

---

## What every run does first

```text
2026-12-20 12:39:45  INFO      Opening portal login page (initiator) …
2026-12-20 12:39:45  INFO      Login page not ready yet (0s) — checking again in 5s …
2026-12-20 12:39:50  INFO      Login page ready after 5s
2026-12-20 12:39:51  INFO      Filled Stage-1 credentials

📱 Google Authenticator code for the INITIATOR login.
   Enter 6-digit code: 123456
...
2026-12-20 12:40:10  INFO      Logged in as initiator ✓
2026-12-20 12:40:10  INFO      Checking the account balance …
💰 Available balance: NPR 3,39,48,712.07
```

1. **Login page.** The script checks every 5 seconds until the username field
   and Login button are ready (gives up after 2 minutes), then fills username,
   password and corporate code.
2. **Authenticator code.** Type the 6-digit code for the login shown (INITIATOR
   or APPROVER). A wrong or expired code gets 3 tries.
3. **Bank password.** Entered for you; the script waits for the dashboard.
4. **Balance.** Read from Bank Service → Account Statement → eye icon, and
   printed before you choose any payment details.

---

## Fund transfer — `fund_transfer.py`

One recipient per transaction, **maximum NPR 20,00,000** each. Each transfer is
initiated, then approved in a separate approver login.

### Commands

```bash
# Ask for everything
python fund_transfer.py

# A saved recipient from the portal's list, Emirates Gold
python fund_transfer.py --account emiratesgold --mode existing

# Recipient rows from the Google Sheet
python fund_transfer.py --account emiratesgold --mode manual

# Recipient rows from a CSV (Enter at the prompt = test_payment.csv)
python fund_transfer.py --account divine --mode csv

# The same, naming the file
python fund_transfer.py --account divine --mode csv --csv march_payments.csv

# Practice run — fills the form, never clicks Initiate
python fund_transfer.py --account divine --mode csv --dry-run

# Approve pending fund transfers only
python fund_transfer.py --account emiratesgold --approver-only
```

### Options

| Option            | What it does                                                                                               |
| ----------------- | ---------------------------------------------------------------------------------------------------------- |
| `--mode existing` | Pick a recipient saved in the portal                                                                       |
| `--mode manual`   | Recipient rows from the Google Sheet (or from `--csv` if given)                                            |
| `--mode csv`      | Recipient rows from a CSV file                                                                             |
| `--csv FILE`      | The CSV to read; skips the CSV prompt                                                                      |
| `--dry-run`       | Log in and fill the form, never click Initiate; no approval follows                                        |
| `--approver-only` | Skip initiating; offer **every pending fund transfer** for approval. Not a preview — approving moves money |

### Walkthrough

```text
Which account do you want to use?                 ← skipped with --account
  [1] Divine Silver
  [2] Emirates Gold
Select account [1/2]: 2

  [1] Saved recipient (choose from the portal's list)    ← skipped with --mode
  [2] New recipient details from the Google Sheet
  [3] New recipient details from a CSV file
Enter 1, 2 or 3: 3

CSV file [Enter = test_payment.csv, or drag in another file]:      ← Enter, or drag a file in
  Using /Users/divinesilver/Desktop/PaymentAutomation/test_payment.csv

  row   2  Rukmini Thapa      0210000040374011  Agricultural Developme  NPR 2,40,589.00
  row   3  Saroj Shrestha     0210000040374012  Nepal SBI Bank Limited  NPR 1,50,000.00
Sheet row number(s) to send, e.g. 3 or 3,5 (q to quit): 3
```

Rows with a problem show `✗` and the reason (bad account number, unknown bank
code, amount over 20 lakh) and can't be picked. For sheet and CSV modes the
rows are chosen **before** login.

After login and the balance:

- **Saved recipient:** the portal's list is printed. Type the **S.N.** to pick,
  any text to filter (`laxmi`, `3021`), Enter to show all, `q` to stop. Then
  `Amount in NPR (max 20,00,000):` and `Remark:`.
- **Sheet / CSV:** for each row you see the sheet amount and the balance:
  ```text
    Sheet amount: NPR 1,50,000.00  |  balance: NPR 53,38,899.87
  Amount in NPR (max 20,00,000) [Enter keeps NPR 1,50,000.00]: 120000
  ```
  Enter keeps it; typing a number replaces it.
- More than the balance → `Use it anyway? [y/N]`.

The form is filled and read back:

```text
  From   : 3027995430110128  EMIRATES GOLD NEPAL PRIVATE LIMITED
  To     : Saroj Shrestha
           0210000040374012  (Nepal SBI Bank Limited)
  Amount : NPR 1,20,000.00
  Remark : Payment for office supplies
  Balance: NPR 53,38,899.87
Type 'yes' to initiate, anything else to skip: yes
```

The portal's pop-up is checked against the account and amount, the charge and
total debit are printed, and Confirm is clicked. If the pop-up shows a warning
such as *"Some difference in beneficiary account name observed"*, you're asked
`Confirm anyway? [y/N]` (`N` clicks Cancel). Saved-recipient mode then asks
`Another transfer? [y/N]` without logging in again.

**Approval** happens in a new browser with the approver login:

1. Fund Transfer → **View Details** on each pending transfer; only transfers
   matching this run (account + amount) are offered.
2. **Approve** → when the 2FA box opens:
   `🔐 2FA box is open. Enter the approver's 6-digit code (Enter to skip):`
3. The code is typed in and **Verify** clicked. A rejected code gets 3 tries.

---

## Bulk transfer and salary payment — `bulk_transfer.py`

connectIPS (Real-Time) → **Bulk Transfer** or → **Salary Payment**. Both use the
same batch form, so one script does both. Many lines in one batch, approved
with **one** 2FA code.

- Any recipient amount over 20 lakh is split into 20-lakh lines to the same
  account: 58 lakh → 20 + 20 + 18 lakh (3 lines).
- Batch Amount and Batch Count are worked out for you.

### Commands

```bash
# Ask for everything (account, payment type, source)
python bulk_transfer.py

# Bulk transfer from the default CSV
python bulk_transfer.py --account divine --payment bulk --source csv

# Salary payment from a named CSV
python bulk_transfer.py --account divine --payment salary --csv salaries_poush.csv

# Bulk transfer from the Google Sheet
python bulk_transfer.py --account emiratesgold --payment bulk --source sheet

# Type recipients into the terminal
python bulk_transfer.py --payment bulk --source type

# Practice run — fills the batch and adds every line, never clicks Initiate
python bulk_transfer.py --account divine --payment salary --source csv --dry-run

# Approve pending batches of one type only
python bulk_transfer.py --account divine --payment salary --approver-only
```

### Options

| Option             | What it does                                                                            |
| ------------------ | --------------------------------------------------------------------------------------- |
| `--payment bulk`   | connectIPS → Bulk Transfer                                                              |
| `--payment salary` | connectIPS → Salary Payment                                                             |
| `--source sheet`   | Recipients from the Google Sheet                                                        |
| `--source csv`     | Recipients from a CSV file                                                              |
| `--source type`    | Type recipients into the terminal                                                       |
| `--csv FILE`       | The CSV to read (implies `--source csv`, skips the CSV prompt)                          |
| `--dry-run`        | Fill the whole batch, never click Initiate; no approval follows                         |
| `--approver-only`  | Skip initiating; offer **every pending batch of that type** for approval. Not a preview |

### Walkthrough

**Before login:**

```text
Which account do you want to use?        ← skipped with --account
Select account [1/2]: 1

Which payment?                           ← skipped with --payment
  [1] Bulk Transfer
  [2] Salary Payment
Enter 1 or 2: 2
```

**After login, the balance is shown first, then you choose the recipients:**

```text
💰 Available balance: NPR 3,39,48,712.07

  [1] Recipients from the Google Sheet   ← skipped with --source / --csv
  [2] Recipients from a CSV file
  [3] Type recipients in here
Enter 1, 2 or 3: 2
CSV file [Enter = test_payment.csv, or drag in another file]:
Sheet row number(s) to send, e.g. 3 or 3,5 (q to quit): 6,7,8
```

- **Sheet / CSV:** pick rows by number. A row without a remark asks for one.
  Picking the same row twice (`5,5`) gives two independent lines.
- **Type:** for each recipient — `Bank code or bank name:` (a code is looked
  up in `BankCode.csv`), `Account number:`, `Account name:`, `Amount in NPR:`,
  `Remark:`, then `Add another recipient? [y/N]`.

**Review and change amounts:**

```text
   1. Prachi Jaiswal     3021790276052001  Laxmi Sunrise Bank Limit   NPR 2,00,000.00
   2. Aayush Jaiswal     3021881122082001  Laxmi Sunrise Bank Limit   NPR 1,00,000.00
  Batch Count  : 2 payment line(s)
  Batch Amount : NPR 3,00,000.00
  Balance      : NPR 3,39,48,712.07
  Enter = continue   c = change amounts   q = quit
  Your choice: c

  1. Prachi Jaiswal (3021790276052001)
Amount in NPR [Enter keeps NPR 2,00,000.00]:              ← Enter keeps it
  2. Aayush Jaiswal (3021881122082001)
Amount in NPR [Enter keeps NPR 1,00,000.00]: 50000       ← new amount
```

The review shows again with the new totals. **Example — 58 lakh to one
account:** pick that row once, press `c`, type `5800000`. The review shows
`→ 3 payments of max 20 lakh` and Batch Count 3. If the batch is more than the
balance, Enter asks `Continue anyway? [y/N]` first.

**Filling the portal:**

1. Opens Bulk Transfer / Salary Payment, picks the debtor account, types Batch
   Amount and Batch Count (`03` for 3, as the portal expects).
2. Adds each line with **Add**. After every line it checks the portal's
   running `Total Batch Count / Total Amount`. The red *"Transaction Batch
   Count/Amount are not equal"* messages are expected until the last line;
   any other red message stops the run.
3. After the last line those two messages must be gone and every account
   must be in the list.

```text
  SALARY PAYMENT — READY TO INITIATE
  From  : 3028034330110130  DIVINE SILVER PRIVATE LIMITED
   1. Prachi Jaiswal       3021790276052001  NPR 2,00,000.00
   2. Aayush Jaiswal       3021881122082001  NPR 50,000.00
  Total : NPR 2,50,000.00 in 2 line(s)
Type 'yes' to initiate, anything else to stop: yes
```

**The validation pop-up:** the script waits (up to 2 minutes) for the pop-up,
then for the portal to validate every account. It checks the batch count, the
amount, every account and **Failed Count 0**, prints

```text
  Portal: batch NPR 2,50,000.00, charge NPR 8.00, total debit NPR 2,50,008.00
  Validation: 2 validated, 0 failed (of 2)
```

and clicks Confirm. If an account failed validation, the failed rows are
printed and you're asked `Confirm anyway? [y/N]`.

**Approval:**

- **Divine Silver** (same initiator and approver login): stays logged in and
  goes to the **Approve** tab.
- **Emirates Gold** (different logins): a new browser logs in as the approver.
- **View Details** on each pending batch; only the batch matching this run
  (count, total, every account) is offered. **Approve** → 2FA prompt →
  **Verify**. One code approves the whole batch.
- After a successful approval:
  ```text
  📥 To keep the transaction details, download them in the browser now.
     Press Enter when you're done (or to skip) …
  ```
  Download in the browser, then press Enter; the files are copied to
  `downloads/` ([see below](#screenshots-and-downloads)).

---

## CSV and Google Sheet format

Used by `fund_transfer.py` (manual / csv modes) and `bulk_transfer.py`.

```csv
Bank Code,Account Number,Account Name,Amount,Remark
0301,0210000040374011,Rukmini Thapa,240589.00,Mangsir rent
0801,19615241800001,SHAMBHU THAKUR,51000,Fund transfer
```

or with the bank's name instead of its code:

```csv
Bank Name,Account Number,Account Name,Amount,Remark
Laxmi Sunrise Bank Limited,3021790276052001,Prachi Jaiswal,200000,Salary Poush
```

- The rows above are examples only — always use verified details.
- In Google Sheets / Excel, format **Bank Code** and **Account Number** as
  **plain text**, or leading zeros (`0210…`) are lost.
- `Bank Code` is looked up in `BankCode.csv` (rows like `0301,Agricultural
  Development Bank Limited`). `Bank Name` must match the portal's dropdown
  exactly (case doesn't matter).
- **Amount:** positive, at most 2 decimals, commas allowed. Fund transfer: max
  20,00,000. Bulk / salary: any amount (split into 20-lakh lines).
- **Remark** may be left blank — you'll be asked for it.

---

## Screenshots and downloads

**Screenshots (`runs/`).** `bulk_transfer.py` saves a screenshot **only when
something fails**, named like `bulk_error_20261220_141706.png`.
`fund_transfer.py` still saves screenshots at each step as well.

**Downloads (`downloads/`).** The browser Playwright opens keeps downloads in a
temporary folder and deletes it when the browser closes — that's why downloaded
files used to disappear (it has nothing to do with headless mode).
`bulk_transfer.py` copies every file downloaded during the run into
`downloads/` before closing, named like
`downloads/20261220_141900_TransactionDetails.xlsx`. Files are never
overwritten; a second file with the same name gets `_2`.

---

## Tuning the scripts (waits, timeouts, defaults)

Open the file in VS Code and search (`Cmd+F`) for the text in the **Find**
column. Times written like `30_000` are **milliseconds** (`30_000` = 30
seconds); plain numbers like `6` are **seconds**.

### Slow portal days — no code change

Set this in the account's env file:

```ini
CP_HEAVY_TRAFFIC=1
```

This switches the login waits to the long set (`[55, 35, 35]` instead of
`[6, 7, 7]`) and lets page loads take up to 90 seconds instead of 30. Set it
back to `0` when the portal is normal again.

### `cp_common.py` — login and navigation (affects every script)

| Find                                                  | Default        | What it controls                                                                                                              | Change it when…                                                                                                                                               |
| ----------------------------------------------------- | -------------- | ----------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `REGULAR_MODE = [6, 7, 7]`                            | `[6, 7, 7]`    | Seconds to wait **[after the authenticator code, after the bank password, after opening a page (older salary scripts only)]** | Login steps fail because the portal hadn't caught up → raise the first two, e.g. `[10, 12, 7]`. Everything works and you want it faster → lower them a little |
| `HEAVY_TRAFFIC_MODE = [55, 35, 35]`                   | `[55, 35, 35]` | The same three waits when `CP_HEAVY_TRAFFIC=1`                                                                                | Heavy-traffic days still fail → raise; they're longer than needed → lower                                                                                     |
| `LOGIN_CHECK_EVERY = 5`                               | `5`            | How often (seconds) it checks whether the login page is ready                                                                 | `1` starts typing within a second of the form appearing                                                                                                       |
| `LOGIN_PAGE_TIMEOUT = 120`                            | `120`          | How long (seconds) it waits for the login page before giving up                                                               | The portal sometimes takes longer than 2 minutes to show the login page                                                                                       |
| `MAX_TOTP_ATTEMPTS = 3`                               | `3`            | Tries for the login authenticator code                                                                                        | You want more or fewer tries                                                                                                                                  |
| `timeout=60_000` (in `page.goto(PORTAL_URL`)          | 60 s           | How long the first connection to the portal may take                                                                          | The very first page load times out                                                                                                                            |
| `return 90_000 if … else 30_000` (in `_page_timeout`) | 30 s / 90 s    | How long a page may take after clicking a sidebar link (Fund Transfer, Bulk Transfer, Salary Payment)                         | Pages time out on normal days → raise `30_000`                                                                                                                |

### `fund_transfer.py`

| Find                                                          | Default            | What it controls                                                                                                               |
| ------------------------------------------------------------- | ------------------ | ------------------------------------------------------------------------------------------------------------------------------ |
| `MAX_PER_TXN = Decimal("2000000")`                            | 20 lakh            | Limit per transaction — also the size `bulk_transfer.py` splits large amounts into. Only change it if the bank's limit changes |
| `default_csv = cp.HERE / "test_payment.csv"`                  | `test_payment.csv` | The CSV used when you press Enter at the CSV prompt (fund transfer)                                                            |
| `headless=False` (in `_new_page`)                             | visible            | `True` hides the browser window. Keep it visible so you can watch and step in                                                  |
| `page.set_default_timeout(30_000)`                            | 30 s               | Default wait for any single click or field                                                                                     |
| `confirm_btn.first.wait_for(state="visible", timeout=20_000)` | 20 s               | Wait for the fund transfer Confirm pop-up after Initiate                                                                       |
| `otp.first.wait_for(state="visible", timeout=15_000)`         | 15 s               | Wait for the approver 2FA box after Approve                                                                                    |
| `otp.first.wait_for(state="hidden", timeout=20_000)`          | 20 s               | How long after Verify before a code is treated as rejected                                                                     |
| `for attempt in range(1, 4):` (in `_approve_with_2fa`)        | 3 tries            | Tries for the approver 2FA code (`range(1, 6)` = 5 tries) — also used by `bulk_transfer.py`                                    |
| `time.sleep(6)` / `time.sleep(5)` (end of `run_approver`)     | 11 s               | Pause before the fund transfer approver browser closes                                                                         |

### `bulk_transfer.py`

| Find                                                                                | Default            | What it controls                                                                                                                   |
| ----------------------------------------------------------------------------------- | ------------------ | ---------------------------------------------------------------------------------------------------------------------------------- |
| `DEFAULT_CSV = cp.HERE / "test_payment.csv"`                                        | `test_payment.csv` | The CSV used when you press Enter at the CSV prompt (bulk / salary)                                                                |
| `cp.SUCCESS_SCREENSHOTS = False`                                                    | failures only      | `True` brings back a screenshot at every step                                                                                      |
| `for attempt in range(1, 61):` + `page.wait_for_timeout(2000)` (in `confirm_popup`) | 60 × 2 s = 2 min   | How long to wait for the validation pop-up after Initiate. `range(1, 91)` = 3 minutes                                              |
| `for _ in range(60):` (in `confirm_popup`)                                          | 60 × 1 s           | How long to wait for every account to be validated inside the pop-up                                                               |
| `page.wait_for_timeout(1500)` (first one, in `add_line`)                            | 1.5 s              | Pause after each **Add** before checking the running totals. Raise to `3000` if the totals check fails because the portal was slow |
| `f"0{count}"` (in `fill_batch_info`)                                                | `03`               | How Batch Count is typed. Use `str(count)` if the portal ever wants a plain `3`                                                    |
| `headless=False`, `set_default_timeout(30_000)` (in `_new_page`)                    | visible, 30 s      | Same as in `fund_transfer.py`                                                                                                      |
| `PAYMENT_TYPES = {`                                                                 | Bulk, Salary       | The payment pages the script knows; each needs its sidebar `route` and `name`                                                      |

### Example: a slow afternoon

Login fails at the bank password step, and the validation pop-up sometimes
takes longer than 2 minutes:

1. In `.env.divine`: `CP_HEAVY_TRAFFIC=1`.
2. In `bulk_transfer.py`, inside `confirm_popup`: `for attempt in range(1, 61):`
   → `for attempt in range(1, 91):` (3 minutes).
3. Run with `--dry-run` first to check the login, then for real.

---

## When something goes wrong

When a step fails, the browser **stays open** so you can see where it stopped,
a screenshot is saved to `runs/`, and the terminal shows the reason:

```text
ERROR     RuntimeError: The portal didn't accept line 2: ['Please enter account number!']
INFO      Screenshot → runs/bulk_error_20261220_141706.png
  Browser left open so you can see where it stopped.
  Press Enter to close …
```

| Message                                                  | What it usually means                                                                           |
| -------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| `Login page didn't load within 120s`                     | Portal down or very slow — try `CP_HEAVY_TRAFFIC=1`                                             |
| `TOTP verification failed after all attempts`            | Wrong authenticator entry or the clock on the phone is off                                      |
| `Expected one matching creditor bank …`                  | The bank name in the CSV doesn't match the portal's dropdown — use the spelling it lists        |
| `After line N the portal shows …`                        | A line didn't go in as expected — check the table in the browser                                |
| `The confirmation pop-up didn't appear within 2 minutes` | Portal slow or showing an error — check the browser; raise the wait (see Tuning)                |
| `Not confirming — the pop-up doesn't match the batch`    | The pop-up shows different amounts or accounts than the script entered — read it in the browser |

**Was money sent?** Nothing is initiated until **Confirm** in the portal's
pop-up is clicked, and nothing is paid until it is approved with a 2FA code.
If a run stops in between, open the portal's **Approve** tab to see whether a
pending transaction exists before running again — so you don't initiate the
same payment twice.

---

## Safety

- Run with `--dry-run` after any change to the scripts or the portal.
- A real payment needs `yes` before Initiate, and approval needs a fresh 2FA
  code.
- `--approver-only` is **not** a preview: it offers every pending transaction
  of that type for approval.
- Pending transactions expire if they aren't approved within 3 days.
- Keep `.env.*`, `credentials.json` and `token_sheets.json` private and out of
  git.

---

## Older salary scripts

`salary_initiate.py` and `salary_approve.py` came first and use an older way
of filling the salary page. `bulk_transfer.py --payment salary` replaces both.
They still run if you need them:

```bash
python salary_initiate.py --csv test.csv --dry-run        # CSV: Full Name,Account Number,Salary Amount,Salary Cleared
python salary_approve.py --dry-run
```