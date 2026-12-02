# CorpPayPayments

Scripts for CorporatePAY (connectIPS) payments, for accounts with initiator and
approver logins. Run every command from this project folder with the
`corporatepay` environment active.

| File | Purpose |
|---|---|
| `fund_transfer.py` | One transfer at a time (max NPR 20,00,000 each) to a saved recipient, or to recipient details from a Google Sheet or CSV, then approval |
| `bulk_transfer.py` | One batch with many payment lines; amounts over 20 lakh are split automatically; one 2FA code approves the whole batch |
| `salary_initiate.py` | Fill and initiate a salary batch from a Google Sheet or CSV |
| `salary_approve.py` | Check a pending salary batch against its record, then approve it |
| `cp_common.py` | Shared login, navigation, balance check, dropdown and sheet helpers |
| `.env.divine`, `.env.emiratesgold` | Credentials and settings for each account |
| `BankCode.csv` | Local `code,bank name` lookup (no header) used when a CSV has a `Bank Code` column |
| `runs/` | Screenshots of each step and errors, plus account-specific salary batch records |

## Setup

```bash
conda activate corporatepay
pip install -r requirements.txt
```

Create `.env.divine` and `.env.emiratesgold` in this folder. Keep them private
and never commit them. If `.env.divine` does not exist, the account picker uses
the existing `.env` for Divine Silver.

### Env file settings

| Setting | Needed for | Description |
|---|---|---|
| `CP_CORPORATE_CODE` | all | Corporate code for the login page |
| `CP_INIT_USERNAME`, `CP_INIT_PASSWORD`, `CP_INIT_BANK_PASSWORD` | all | Initiator login |
| `CP_APPR_USERNAME`, `CP_APPR_PASSWORD`, `CP_APPR_BANK_PASSWORD` | all | Approver login. If it's the same login as the initiator (Divine Silver), `bulk_transfer.py` approves in the same session |
| `CP_DEBTOR_ACCOUNT` | optional | Account number to debit, only needed if the Debtor Account dropdown has more than one account |
| `CP_TRANSFER_SHEET_ID`, `CP_TRANSFER_SHEET_RANGE` | sheet mode | Google Sheet for fund/bulk transfer recipients (range defaults to `Sheet1!A1:E`) |
| `CP_SALARY_SHEET_ID`, `CP_SALARY_SHEET_RANGE` | salary | Google Sheet for salaries (range defaults to `Sheet1!A1:D`) |
| `CP_GOOGLE_CREDENTIALS`, `CP_SHEETS_TOKEN` | sheet mode | Google OAuth client file and token file (default `credentials.json`, `token_sheets.json`) |
| `CP_HEAVY_TRAFFIC` | optional | `1` = much longer waits when the portal is slow (festivals etc.) |

## Options shared by every script

| Option | Description |
|---|---|
| *(none)* | Asks: `[1] Divine Silver  [2] Emirates Gold`, then loads that account's env file |
| `--account divine` / `--account emiratesgold` | Pick the account without the prompt |
| `--env FILE` | Load a specific env file without the prompt (relative to this folder) |
| `-h`, `--help` | Show the script's options |

Use either `--account` or `--env`, not both.

## What happens at every login

1. The script fills username, password and corporate code.
2. **`📱 Google Authenticator code for the INITIATOR/APPROVER login`** — type the
   6-digit code. A wrong or expired code gets up to 3 tries.
3. It enters the bank password and waits for the dashboard.

---

## Fund transfer: `fund_transfer.py`

One recipient per transaction, maximum NPR 20,00,000 each.

### Commands

```bash
# Ask for everything
python fund_transfer.py

# Saved recipient from the portal's list
python fund_transfer.py --account emiratesgold --mode existing

# Recipients from the Google Sheet in CP_TRANSFER_SHEET_ID
python fund_transfer.py --account emiratesgold --mode manual

# Recipients from a CSV (asks for the file if --csv is left out)
python fund_transfer.py --account divine --mode csv --csv test_payment.csv

# Practice run: fills the form, never clicks Initiate
python fund_transfer.py --account divine --mode csv --csv test_payment.csv --dry-run

# Approve pending fund transfers only (no initiating)
python fund_transfer.py --account emiratesgold --approver-only
```

### Options

| Option | Description |
|---|---|
| `--mode existing` | Pick a recipient already saved in the portal |
| `--mode manual` | New recipient details from the Google Sheet (or from `--csv` if given) |
| `--mode csv` | New recipient details from a CSV file |
| `--csv FILE` | The CSV file to read; skips the file prompt |
| `--dry-run` | Log in and fill the form, but never click Initiate; no approval follows |
| `--approver-only` | Skip initiating; offer **every pending fund transfer** for approval. Not a dry run — approving moves money |

### Navigating the prompts

```text
Which account do you want to use?          ← skipped with --account / --env
  [1] Divine Silver
  [2] Emirates Gold

  [1] Saved recipient (choose from the portal's list)    ← skipped with --mode
  [2] New recipient details from the Google Sheet
  [3] New recipient details from a CSV file
```

**Sheet / CSV (options 2 and 3)** — before login:
- `CSV file (drag it into this window, or type the path):` — only for option 3
  without `--csv`. Dragging the file into Terminal works.
- The rows are listed with their row number; rows with a problem show `✗` and
  the reason. `Sheet row number(s) to send, e.g. 3 or 3,5 (q to quit):`
  picks which rows to send. Each one becomes its own transaction.

**After login (all modes):**
1. `💰 Available balance: NPR …` — read from Bank Service → Account Statement.
2. **Saved recipient:** the list is printed. Type the **S.N.** to pick, any
   text to filter (name, account or bank), Enter to show all, `q` to stop.
   Then `Amount in NPR (max 20,00,000):` and `Remark:`.
   **Sheet / CSV:** for each row it shows the sheet amount and the balance:
   `Amount in NPR (max 20,00,000) [Enter keeps NPR …]:` — press Enter to keep
   it or type a new amount. A row with no remark asks for one.
3. If an amount is more than the balance: `Use it anyway? [y/N]`.
4. The form is filled and read back (from, to, amount, remark, balance).
   `Type 'yes' to initiate, anything else to skip:`
5. The portal's pop-up is checked against the account and amount. The charge
   and total debit are printed. If the portal shows a warning (for example
   *"Some difference in beneficiary account name observed"*):
   `Confirm anyway? [y/N]` — `N` clicks Cancel.
6. Saved-recipient mode then asks `Another transfer? [y/N]` (same login, no new
   TOTP). Sheet/CSV mode moves to the next chosen row.

**Approval** (a new browser, approver login):
1. It opens Fund Transfer, clicks **View Details** on each pending transfer and
   only offers the ones that match what was just initiated (account + amount).
2. Clicks **Approve**, waits for the 2FA box, then:
   `🔐 2FA box is open. Enter the approver's 6-digit code (Enter to skip):`
3. Types the code, clicks **Verify**. A rejected code gets up to 3 tries.

With `--approver-only` every pending transfer is offered one by one; Enter at
the 2FA prompt skips it.

### CSV / Sheet format (fund and bulk transfer)

```csv
Bank Code,Account Number,Account Name,Amount,Remark
0101,001234567890,Test Recipient,100.00,Test transfer
```

or with the bank name instead of the code:

```csv
Bank Name,Account Number,Account Name,Amount,Remark
Nepal Bank Limited,001234567890,Test Recipient,100.00,Test transfer
```

- The example account is illustrative — use verified details.
- Format **Bank Code** and **Account Number** as plain text in spreadsheets so
  leading zeros survive.
- Bank codes are looked up in `BankCode.csv`. Bank names must match the
  portal's dropdown (case doesn't matter).
- Amount: positive, at most 2 decimals. Fund transfer: max NPR 20,00,000.
  Bulk transfer: any amount (split into 20-lakh lines).
- Remark may be blank; you'll be asked for it.

---

## Bulk transfer: `bulk_transfer.py`

connectIPS (Real-Time) → Bulk Transfer. Many payment lines in one batch,
approved with **one** 2FA code. Any recipient amount over NPR 20,00,000 is split
into 20-lakh lines to the same account (35 lakh → 20 lakh + 15 lakh). Batch
Amount and Batch Count are calculated for you.

### Commands

```bash
# Ask for everything
python bulk_transfer.py

# From a CSV
python bulk_transfer.py --account divine --source csv --csv test_payment.csv

# From the Google Sheet in CP_TRANSFER_SHEET_ID
python bulk_transfer.py --account divine --source sheet

# Type the recipients into the terminal
python bulk_transfer.py --account divine --source type

# Practice run: fills Batch Information and adds every line, never clicks Initiate
python bulk_transfer.py --account divine --source csv --csv test_payment.csv --dry-run

# Approve pending bulk batches only
python bulk_transfer.py --account divine --approver-only
```

### Options

| Option | Description |
|---|---|
| `--source sheet` | Recipients from the Google Sheet |
| `--source csv` | Recipients from a CSV file |
| `--source type` | Type recipients into the terminal one at a time |
| `--csv FILE` | The CSV file to read (implies `--source csv`) |
| `--dry-run` | Fill the whole batch, but never click Initiate; no approval follows |
| `--approver-only` | Skip initiating; offer **every pending bulk batch** for approval. Not a dry run |

### Navigating the prompts

```text
  [1] Recipients from the Google Sheet      ← skipped with --source / --csv
  [2] Recipients from a CSV file
  [3] Type recipients in here
```

**Before login:**
- **Sheet / CSV:** pick rows the same way as fund transfer (`3` or `3,5`).
  Rows without a remark ask for one.
- **Type:** for each recipient — `Bank code or bank name:` (a code is looked up
  in `BankCode.csv`), `Account number:`, `Account name:`, `Amount in NPR:`,
  `Remark:`, then `Add another recipient? [y/N]`.

**After login:**
1. `💰 Available balance: NPR …`
2. The batch review: every recipient, how many lines each becomes, Batch
   Count, Batch Amount and the balance (flagged if the batch is larger).
   `Type 'yes' to fill the batch, a number to change that recipient's amount, or q to quit:`
   — type a recipient's number to change their amount, then the review shows again.
3. The script opens Bulk Transfer, picks the debtor account, types Batch
   Amount and Batch Count, and **Add**s each line. It checks the portal's
   `Total Batch Count / Total Amount` and that every account is listed.
4. The full batch is printed. `Type 'yes' to initiate, anything else to stop:`
5. The portal's pop-up is checked: batch count, batch amount, every account,
   and that **every account validated** (Failed Count 0). If not, the failed
   rows are printed and it asks `Confirm anyway? [y/N]`. The charge and total
   debit are printed, then it clicks Confirm.

**Approval:**
- **Same initiator and approver login (Divine Silver):** stays logged in and
  goes to Bulk Transfer → Approve tab.
- **Different logins:** a new browser logs in as the approver.
- It clicks **View Details** on each pending batch and only offers the one that
  matches (count, total, every account). Then **Approve** → 2FA prompt →
  **Verify**, exactly as in fund transfer. One code approves the whole batch.

---

## Salary payment: `salary_initiate.py`

```bash
python salary_initiate.py                                         # Google Sheet
python salary_initiate.py --csv test.csv --dry-run                # practice run
python salary_initiate.py --csv test.csv --remark "Salary Payment Kartik"
python salary_initiate.py --account divine --dry-run
```

| Option | Description |
|---|---|
| `--csv FILE` | Read salary rows from a CSV instead of the Google Sheet |
| `--remark TEXT` | Remark for every employee; asked for if left out |
| `--dry-run` | Fill and check the batch, but do not click Initiate or save a batch record |

Salary CSV header:

```csv
Full Name,Account Number,Salary Amount,Salary Cleared
```

Only rows with `Salary Cleared` = `Y` are paid. Before login the batch is shown
and you must type `yes`. Without `--dry-run`, it clicks Initiate and saves a
batch record for the selected account. Initiation is not approval.

## Salary approval: `salary_approve.py`

```bash
python salary_approve.py                          # check, then approve
python salary_approve.py --dry-run                # check only, never approve
python salary_approve.py --account emiratesgold
```

| Option | Description |
|---|---|
| `--dry-run` | Open and check the batch, but do not click Approve |

It checks the pending batch against the record from `salary_initiate.py` (use
the same account for both). Without `--dry-run` you type `approve` before it
clicks Approve; finish any portal confirmation or 2FA in the browser.

---

## Safety

- Run with `--dry-run` first whenever something has changed.
- Without `--dry-run`, initiating and approving can move money. Every real
  transfer needs `yes` before Initiate, and approval needs a fresh 2FA code.
- `--approver-only` is **not** a preview: it offers every pending transfer or
  batch for approval.
- Pending transfers expire if not approved within 3 days.
- When something stops, the browser stays open and a screenshot is saved in
  `runs/`.
