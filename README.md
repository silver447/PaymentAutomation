# CorpPayPayments

Scripts for CorporatePAY workflows with separate initiator and approver logins.
Run commands from this project folder with the `corporatepay` environment active.

| File | Purpose |
|---|---|
| `fund_transfer.py` | Initiate a one-off transfer to a saved recipient or recipient details from a sheet/CSV; optionally continue to approval |
| `salary_initiate.py` | Fill and initiate a salary batch from a Google Sheet or CSV |
| `salary_approve.py` | Verify a pending salary batch against its record, then approve it |
| `cp_common.py` | Shared login, navigation, environment, and browser helpers |
| `.env.divine`, `.env.emiratesgold` | Credentials and settings for each account |
| `BankCode.csv` | Local bank-code-to-name lookup used by fund transfers |
| `runs/` | Screenshots and account-specific salary batch records |

## Setup

```bash
conda activate corporatepay
pip install -r requirements.txt
```

Create `.env.divine` and `.env.emiratesgold` in this folder and put the
appropriate account's credentials/settings in each. Keep credentials private
and do not share or commit these files. If `.env.divine` does not exist, the
account picker uses the existing `.env` for Divine Silver, so it can be renamed
when convenient.

By default, each script asks which account to use:

```text
[1] Divine Silver
[2] Emirates Gold
```

The scripts load `.env.divine` or `.env.emiratesgold` accordingly. Select the
same account when initiating and approving a salary batch; each account has its
own batch record. Batch records created before account-specific records were
added are not automatically assigned to either profile; a pending older batch
may therefore need to be handled using its original workflow.

## Account selection options

These options apply to all three scripts:

| Option | Description |
|---|---|
| *(no account option)* | Prompt for Divine Silver or Emirates Gold, then load that profile's env file |
| `--account divine` | Use `.env.divine` without prompting |
| `--account emiratesgold` | Use `.env.emiratesgold` without prompting |
| `--env FILE` | Load a specific env file without prompting; relative paths are resolved from this project folder |

Use either `--account` or `--env`, not both. For example:

```bash
python salary_initiate.py --account divine --dry-run
python salary_initiate.py --env .env.emiratesgold --dry-run
```

All scripts also support `-h` or `--help` to print their available options.

## Fund transfer: `fund_transfer.py`

```bash
python fund_transfer.py
```

With no options, the script asks for an account, then asks whether to use a
saved recipient or enter new recipient details from a sheet. Without `--dry-run`,
a transfer can be initiated after you review the form and type `yes`.

### Fund-transfer examples

```bash
# Dry-run a local CSV for Divine Silver (form is filled; Initiate is not clicked)
python fund_transfer.py --account divine --mode manual --csv test_payment.csv --dry-run

# Use the spreadsheet configured in .env.emiratesgold for manual recipient details
python fund_transfer.py --account emiratesgold --mode manual

# Choose a saved recipient from the portal
python fund_transfer.py --mode existing

# Use a custom environment file and a local CSV
python fund_transfer.py --env .env.divine --mode manual --csv test_payment.csv --dry-run

# Show all options
python fund_transfer.py --help
```

### Fund-transfer options

| Option | Description |
|---|---|
| `--mode existing` | Select a recipient already saved in the portal |
| `--mode manual` | Use new recipient details from a configured Google Sheet or `--csv` file |
| `--csv FILE` | Read recipient rows from a local CSV instead of Google Sheets; used with manual mode |
| `--dry-run` | Log in and fill/review the form, but never click Initiate; no approval follows. It does not make `--approver-only` safe |
| `--approver-only` | Skip initiation and review **all pending fund transfers** for approval. This is not a dry run; approving requires the approver's 2FA code and can move money |

If `--mode` is omitted, the script asks you to choose `existing` or `manual`.
For manual mode without `--csv`, configure `CP_TRANSFER_SHEET_ID` in the
selected env file. Transfers are limited to NPR 20,00,000 each. Each real
transfer is shown for review and requires you to type `yes` before Initiate;
the portal may also show a confirmation pop-up or warning.

### Fund-transfer CSV format

Use one row per recipient, with this header:

```csv
Bank Code,Account Number,Account Name,Amount,Remark
```

For example:

```csv
0101,001234567890,Test Recipient,100.00,Test transfer
```

The recipient/account in this example is only illustrative; replace it with
verified details. Bank codes are looked up in the local, headerless
`BankCode.csv` file, whose rows have the format `code,bank name`. You can also
use a `Bank Name` column instead of `Bank Code`:

```csv
Bank Name,Account Number,Account Name,Amount,Remark
Nepal Bank Limited,001234567890,Test Recipient,100.00,Test transfer
```

Format **Bank Code** and **Account Number** as plain text in spreadsheet
software so leading zeros are preserved. Bank names entered directly must match
the portal dropdown (case does not matter). Amount must be positive, have at
most two decimal places, and not exceed NPR 20,00,000.

## Salary payment: `salary_initiate.py`

```bash
# Use the Google Sheet configured in the selected account's env file
python salary_initiate.py

# Dry-run a local CSV: fills and verifies the batch, but does not click Initiate
python salary_initiate.py --csv test.csv --dry-run

# Initiate a batch from a local CSV after reviewing it
python salary_initiate.py --csv test.csv --remark "Salary Payment Kartik"

# Skip the account prompt and dry-run the Google Sheet for Divine Silver
python salary_initiate.py --account divine --dry-run

# Show all options
python salary_initiate.py --help
```

Salary CSV header:

```csv
Full Name,Account Number,Salary Amount,Salary Cleared
```

Only rows with `Salary Cleared` set to `Y` are included. Without `--remark`, the
script prompts for a remark. Before login it displays the proposed batch and
requires you to type `yes`; without `--dry-run`, it then clicks Initiate and
saves a batch record for the selected account. Initiation is not approval.

### Salary-initiation options

| Option | Description |
|---|---|
| `--account divine` / `--account emiratesgold` | Choose an account profile without prompting |
| `--env FILE` | Load a specific env file without prompting |
| `--csv FILE` | Read salary rows from a local CSV instead of the Google Sheet |
| `--remark TEXT` | Set the remark for every employee in the batch; if omitted, the script prompts |
| `--dry-run` | Fill and verify the batch in the browser, but do not click Initiate or save a new batch record |

Without `--csv`, configure `CP_SALARY_SHEET_ID` in the selected env file.

## Salary approval: `salary_approve.py`

```bash
# Choose the account, verify its pending batch, then approve after confirmation
python salary_approve.py

# Open and verify the selected account's batch without approving it
python salary_approve.py --dry-run

# Skip the prompt
python salary_approve.py --account emiratesgold

# Show all options
python salary_approve.py --help
```

The approver script checks the pending portal batch against the account-specific
record written by `salary_initiate.py`. Without `--dry-run`, it requires you to
type `approve` after verification before it clicks Approve. Complete any portal
confirmation or authentication steps shown in the browser.

### Salary-approval options

| Option | Description |
|---|---|
| `--account divine` / `--account emiratesgold` | Choose an account profile without prompting |
| `--env FILE` | Load a specific env file without prompting |
| `--dry-run` | Open and verify the batch, but do not click Approve |

## Safety and help

Use `--dry-run` first to check the selected account and payment details. Remove
`--dry-run` only when you intend to perform the action: fund transfer
initiation, salary initiation, and salary approval can lead to money moving.
Do not use `fund_transfer.py --approver-only` as a preview; it can offer any
pending fund transfer for approval.
