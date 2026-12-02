"""
CorporatePAY — Fund Transfer: INITIATE (initiator account)
==========================================================
connectIPS (Real-Time) → Fund Transfer → Initiation. One recipient per
transaction, maximum 20 lakh (NPR 20,00,000) each.

Two ways to pick who gets paid:

  existing  the portal's saved recipients are listed in the terminal; you pick
            one, type the amount and remark. You can repeat without logging in
            again.
  manual    rows come from a Google Sheet (or CSV) with columns
              Bank Code or Bank Name | Account Number | Account Name | Amount | Remark
            you pick which rows to send; each becomes its own transaction.

Every transaction is filled in, read back off the form, and shown to you;
Initiate is clicked only after you type 'yes'. Approval stays with the
approver.

  python fund_transfer.py                     # asks which mode
  python fund_transfer.py --mode existing
  python fund_transfer.py --mode manual       # reads CP_TRANSFER_SHEET_ID
  python fund_transfer.py --mode manual --csv transfers.csv
  python fund_transfer.py --dry-run           # fill everything, never click Initiate
"""

import csv
import os
import re
import sys
import argparse
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta
from pathlib import Path
import time

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

import cp_common as cp

log = cp.log

MAX_PER_TXN = Decimal("2000000")        # 20 lakh — portal limit per Fund Transfer

TRANSFER_COLS = ["Account Number", "Account Name", "Amount", "Remark"]
BANK_CODES_FILE = cp.HERE / "BankCode.csv"

# Labels on the "Enter Details Manually" form. Not yet seen — several guesses each.
ACCT_LABELS = ["Creditor Account Number", "Account Number", "Creditor Account No.", "Account No."]
NAME_LABELS = ["Creditor Account Name", "Account Name", "Creditor Name"]
AMOUNT_LABELS = ["Transaction Amount", "Amount"]
REMARK_LABELS = ["Remark", "Remarks"]


# ── Amounts and prompts ───────────────────────────────────────────────────────

def parse_amount(raw, limit=MAX_PER_TXN) -> Decimal:
    s = str(raw or "").strip().replace(",", "")
    if s.upper().startswith("NPR"):
        s = s[3:].strip()
    try:
        amount = Decimal(s)
    except InvalidOperation:
        raise ValueError(f"'{raw}' is not a number")
    if amount <= 0:
        raise ValueError("amount must be more than zero")
    if amount.as_tuple().exponent < -2:
        raise ValueError("more than 2 decimal places")
    if limit is not None and amount > limit:
        raise ValueError(f"{cp.npr(amount)} is over the 20 lakh limit per transaction")
    return amount


def ask_amount(default=None, balance=None, limit=MAX_PER_TXN) -> Decimal:
    """Ask for an amount. Enter keeps `default`; warns if it's over `balance`."""
    cap = f" (max {cp.npr(limit)[4:]})" if limit is not None else ""
    keep = f" [Enter keeps {cp.npr(default)}]" if default is not None else ""
    while True:
        raw = input(f"Amount in NPR{cap}{keep}: ").strip()
        if not raw and default is not None:
            amount = default
        else:
            try:
                amount = parse_amount(raw, limit)
            except ValueError as e:
                print(f"  ⚠  {e}")
                continue
        if balance is not None and amount > balance:
            if input(f"  ⚠  That's more than the balance ({cp.npr(balance)}). "
                     f"Use it anyway? [y/N]: ").strip().lower() != "y":
                continue
        return amount


def ask_remark() -> str:
    remark = ""
    while not remark:
        remark = input("Remark: ").strip()
    return remark


# ── Manual mode: the sheet ────────────────────────────────────────────────────

def normalize_bank_code(raw) -> str:
    code = str(raw or "").strip()
    if not code.isdigit():
        raise ValueError(f"bank code '{code}' must be digits only")
    return code.zfill(4) if len(code) < 4 else code


def load_bank_codes(path: Path = BANK_CODES_FILE) -> dict:
    bank_codes = {}
    with path.open(newline="", encoding="utf-8-sig") as fh:
        for line_no, row in enumerate(csv.reader(fh), start=1):
            if not row or not any(cell.strip() for cell in row):
                continue
            if len(row) < 2:
                raise ValueError(f"{path.name}:{line_no} must contain a code and bank name")
            code = normalize_bank_code(row[0])
            name = ", ".join(part.strip() for part in row[1:] if part.strip())
            if not name:
                raise ValueError(f"{path.name}:{line_no} has no bank name")
            if code in bank_codes and bank_codes[code].casefold() != name.casefold():
                raise ValueError(f"{path.name}:{line_no} repeats bank code {code} with a different name")
            bank_codes[code] = name
    return bank_codes


def load_manual_rows(csv_path, limit=MAX_PER_TXN) -> list:
    if csv_path:
        rows = cp.read_csv_rows(Path(csv_path).expanduser())
    else:
        sheet_id = os.getenv("CP_TRANSFER_SHEET_ID")
        if not sheet_id:
            print("Set CP_TRANSFER_SHEET_ID in the env file, or pass --csv <file>.")
            sys.exit(1)
        rows = cp.read_sheet_rows(sheet_id, os.getenv("CP_TRANSFER_SHEET_RANGE", "Sheet1!A1:E"))
    if not rows:
        print("The transfer sheet is empty.")
        sys.exit(1)
    missing = [c for c in TRANSFER_COLS if c not in rows[0]]
    has_bank_column = "Bank Name" in rows[0] or "Bank Code" in rows[0]
    if not has_bank_column:
        missing.append("Bank Name or Bank Code")
    if missing:
        print(f"Sheet is missing column(s): {missing}")
        sys.exit(1)

    bank_codes = load_bank_codes() if "Bank Code" in rows[0] else {}
    transfers = []
    for row in rows:
        bank = str(row.get("Bank Name") or "").strip()
        code = str(row.get("Bank Code") or "").strip()
        account = str(row.get("Account Number") or "").strip()
        name = str(row.get("Account Name") or "").strip()
        if not (bank or code or account or name):
            continue
        t = {"row_no": row["_row_no"], "bank": bank, "bank_code": code,
             "account": account, "name": name,
             "remark": str(row.get("Remark") or "").strip(), "amount": None, "problem": None}
        try:
            if code:
                normalized_code = normalize_bank_code(code)
                if normalized_code not in bank_codes:
                    raise ValueError(f"bank code {normalized_code} was not found in {BANK_CODES_FILE.name}")
                mapped_bank = bank_codes[normalized_code]
                if bank and bank.casefold() != mapped_bank.casefold():
                    raise ValueError(f"bank code {normalized_code} maps to '{mapped_bank}', "
                                     f"not '{bank}'")
                bank = mapped_bank
                t["bank"] = bank
                t["bank_code"] = normalized_code
            if not bank:
                raise ValueError("no bank name or bank code")
            if not account.isdigit():
                raise ValueError(f"account '{account}' must be digits only")
            if not name:
                raise ValueError("no account name")
            t["amount"] = parse_amount(row.get("Amount"), limit)
        except ValueError as e:
            t["problem"] = str(e)
        transfers.append(t)
    return transfers


def pick_manual_rows(transfers: list) -> list:
    print("\n" + "═" * 92)
    print("  TRANSFERS IN THE SHEET")
    print("═" * 92)
    for t in transfers:
        tail = cp.npr(t["amount"]) if not t["problem"] else f"✗ {t['problem']}"
        print(f"  row {t['row_no']:>3}  {t['name'][:30]:<30}  {t['account']:>18}  "
              f"{t['bank'][:22]:<22}  {tail}")
    print("═" * 92)
    by_row = {str(t["row_no"]): t for t in transfers}
    while True:
        ans = input("Sheet row number(s) to send, e.g. 3 or 3,5 (q to quit): ").strip()
        if ans.lower() == "q":
            sys.exit(0)
        picked, bad = [], []
        for part in [p.strip() for p in ans.split(",") if p.strip()]:
            t = by_row.get(part)
            if t is None or t["problem"]:
                bad.append(part)
            else:
                picked.append(dict(t))      # a copy, so "5,5" gives two independent rows
        if picked and not bad:
            return picked
        print(f"  ⚠  Can't send row(s): {', '.join(bad) or '(none chosen)'}")


# ── Portal: existing recipients ───────────────────────────────────────────────

GRID = '.ag-root[role="grid"]'     # the recipient list is an AG Grid, not a <table>
GRID_COLUMNS = {"sn": "s.n.", "account": "account number", "name": "account name", "bank": "bank name"}


def list_existing(page) -> list:
    page.get_by_text("Select Existing Recipients", exact=True).first.click()
    try:
        page.wait_for_selector(f"{GRID} .ag-center-cols-container .ag-row", timeout=20_000)
    except PWTimeout:
        raise RuntimeError("The saved-recipient list didn't appear after clicking "
                           "'Select Existing Recipients'.")
    page.wait_for_timeout(800)
    grid = page.locator(GRID).first

    # Map header text → AG Grid col-id, so cells are read by column name, not position
    col_ids = {}
    headers = grid.locator(".ag-header-cell[col-id]")
    for i in range(headers.count()):
        text = headers.nth(i).inner_text().strip().casefold()
        if text:
            col_ids[text] = headers.nth(i).get_attribute("col-id")
    missing = [h for h in GRID_COLUMNS.values() if h not in col_ids]
    if missing:
        raise RuntimeError(f"Recipient list is missing column(s) {missing}; found {list(col_ids)}")

    # Each row exists twice in AG Grid (pinned checkbox part + centre part),
    # linked by row-index. Read the text from the centre part.
    rows = grid.locator(".ag-center-cols-container .ag-row[row-index]")
    recips = []
    for i in range(rows.count()):
        row = rows.nth(i)
        cell = {key: row.locator(f'.ag-cell[col-id="{col_ids[header]}"]').first.inner_text().strip()
                for key, header in GRID_COLUMNS.items()}
        cell["row_index"] = row.get_attribute("row-index")
        recips.append(cell)
    recips.sort(key=lambda r: int(r["row_index"]))
    if not recips:
        raise RuntimeError("The saved-recipient list is empty.")

    expected = int(grid.get_attribute("aria-rowcount") or 0) - 1      # minus header row
    if expected > len(recips):
        print(f"\n⚠️  The grid says {expected} recipients but only {len(recips)} are loaded.")
    if page.locator(".ag-paging-panel").count() and page.locator(".ag-paging-panel").first.is_visible():
        print("\n⚠️  The recipient list is paginated — only the current page is listed here.")
    return recips


def choose_existing(recips: list):
    shown = recips
    while True:
        print("\n" + "─" * 92)
        for r in shown:
            print(f"  {r['sn']:>3}  {r['account']:>18}  {r['name'][:34]:<34}  {r['bank']}")
        print("─" * 92)
        ans = input("Pick by S.N., type text to filter, Enter to show all, q to quit: ").strip()
        if ans.lower() == "q":
            return None
        if not ans:
            shown = recips
        elif ans.isdigit() and len(ans) <= 3:
            match = [r for r in recips if r["sn"] == ans]
            if len(match) == 1:
                return match[0]
            print(f"  ⚠  No recipient with S.N. {ans}")
        else:
            key = ans.casefold()
            shown = [r for r in recips
                     if key in f"{r['name']} {r['account']} {r['bank']}".casefold()] or recips
            if shown is recips:
                print(f"  ⚠  Nothing matches '{ans}'")


def _selected_rows(grid) -> set:
    """row-index of every selected row (AG Grid marks both halves of the row)."""
    found = set()
    marked = grid.locator('.ag-row.ag-row-selected, .ag-row[aria-selected="true"]')
    for i in range(marked.count()):
        found.add(marked.nth(i).get_attribute("row-index"))
    if not found:                       # app may keep its own checkbox state instead
        ticked = grid.locator('.ag-row:has(input[type="checkbox"]:checked)')
        for i in range(ticked.count()):
            found.add(ticked.nth(i).get_attribute("row-index"))
    return found


def tick_recipient(page, r: dict):
    grid = page.locator(GRID).first
    idx = r["row_index"]
    row = grid.locator(f'.ag-pinned-left-cols-container .ag-row[row-index="{idx}"]')
    if row.count() == 0:
        row = grid.locator(f'.ag-center-cols-container .ag-row[row-index="{idx}"]')
    box = row.locator('input[type="checkbox"]').first
    if box.count():
        try:
            box.check(timeout=3000)
        except Exception:
            box.click(force=True)
    else:
        row.locator(".ag-cell").first.click()
    page.wait_for_timeout(500)

    selected = _selected_rows(grid)
    if selected != {idx}:
        raise RuntimeError(f"Expected only row {r['sn']} ({r['account']}) to be selected, "
                           f"but the grid shows row-index {sorted(selected) or 'none'}.")
    log.info(f"Selected recipient {r['sn']}: {r['name']} ({r['account']})")


# ── Portal: manual entry ──────────────────────────────────────────────────────

def choose_bank(page, bank: str) -> str:
    # Search on the first word so a near-miss spelling still lists candidates
    return cp.pick_dropdown(
        page, "Creditor Bank Name",
        match=lambda t: t.casefold() == bank.casefold(),
        search=bank.split()[0],
        what=f"creditor bank '{bank}'",
    )


def fill_manual(page, t: dict):
    page.get_by_text("Enter Details Manually", exact=True).first.click()
    page.wait_for_timeout(1000)

    bank_shown = choose_bank(page, t["bank"])
    for labels, value, what in ((ACCT_LABELS, t["account"], "creditor account number"),
                                (NAME_LABELS, t["name"], "creditor account name")):
        field = cp.field_by_label(page, labels)
        if field is None:
            raise RuntimeError(f"Couldn't find the {what} field — send Claude a screenshot "
                               f"of the 'Enter Details Manually' form.")
        cp.type_into(page, field, value)
        if field.input_value().strip() != value:
            raise RuntimeError(f"The {what} field shows '{field.input_value()}', "
                               f"expected '{value}'.")
    return bank_shown


# ── Portal: amount, remark, initiate ──────────────────────────────────────────

def fill_amount_remark(page, amount: Decimal, remark: str) -> Decimal:
    field = cp.field_by_label(page, AMOUNT_LABELS)
    if field is None:
        raise RuntimeError("Couldn't find the Transaction Amount field.")
    cp.type_into(page, field, f"{amount:.2f}")
    shown = cp.amount_shown(field)
    if shown != amount:
        raise RuntimeError(f"Amount field shows '{field.input_value()}', expected {amount:.2f}.")

    box = cp.field_by_label(page, REMARK_LABELS, "input, textarea")
    if box is None:
        raise RuntimeError("Couldn't find the Remark field.")
    cp.type_into(page, box, remark)
    if box.input_value().strip() != remark:
        raise RuntimeError(f"Remark field shows '{box.input_value()}', expected '{remark}'.")
    return shown


def handle_confirm_popup(page, account: str, amount: Decimal) -> bool:
    """After Initiate the portal shows a review pop-up (Debit/Credit Information,
    Charge, Total) with Cancel / Confirm. Check it shows OUR account and amount,
    stop for any warning it raises, then click Confirm."""
    confirm_btn = page.get_by_role("button", name="Confirm", exact=True)
    try:
        confirm_btn.first.wait_for(state="visible", timeout=20_000)
    except PWTimeout:
        raise RuntimeError("The confirmation pop-up didn't appear after Initiate — "
                           "check the browser for a red validation message.")
    # The portal's own modal: div.modal.modal__overlay > div.modal__content
    # (no Bootstrap .show / role=dialog, which is why the old selector timed out)
    modal = page.locator(".modal__content").filter(
        has=page.get_by_role("button", name="Confirm", exact=True)).last
    text = modal.inner_text()
    cp.screenshot(page, "transfer_confirm_popup")

    expected_amount = cp.npr(amount)[4:]                    # '16,40,000.00'
    if account not in text or expected_amount not in text:
        raise RuntimeError(f"The pop-up doesn't show account {account} and amount "
                           f"{expected_amount} — not confirming. Check the browser.")

    charge = re.search(r"Charge Amount\s*NPR\s*([\d,.]+)", text)
    total = re.search(r"Total Amount\s*NPR\s*([\d,.]+)", text)
    if charge and total:
        print(f"  Portal: charge NPR {charge.group(1)}, total debit NPR {total.group(1)}")

    # e.g. "Some difference in beneficiary account name observed …" — a red box
    # at the top of .modal-body. Anything in the body above "Debit Information"
    # counts as a warning, so an unknown CSS class can't make us miss one.
    body = modal.locator(".modal-body").first
    body_text = body.inner_text() if body.count() else text
    warning = body_text.split("Debit Information")[0].strip()
    if warning:
        print(f"\n⚠️  PORTAL WARNING:\n   {warning}")
        if input("   Confirm anyway? [y/N]: ").strip().lower() != "y":
            modal.get_by_role("button", name="Cancel", exact=True).first.click()
            print("  Cancelled in the pop-up — not initiated.")
            return False

    modal.get_by_role("button", name="Confirm", exact=True).first.click()
    try:
        confirm_btn.first.wait_for(state="hidden", timeout=30_000)
    except PWTimeout:
        raise RuntimeError("The pop-up didn't close after Confirm — check the browser.")
    page.wait_for_timeout(2500)
    cp.screenshot(page, "transfer_confirmed")
    toast = page.locator("[role='alert'], .Toastify__toast, .toast")
    if toast.count() and toast.first.is_visible():
        log.info(f"Portal says: {toast.first.inner_text().strip()[:200]}")
    log.info("Confirmed ✓")
    return True


def balance_line(amount: Decimal, balance: Decimal) -> str:
    note = "   ⚠ MORE THAN THE BALANCE" if amount > balance else ""
    return f"Balance: {cp.npr(balance)}{note}"


def confirm_and_initiate(page, lines: list, account: str, amount: Decimal, dry_run: bool) -> bool:
    cp.screenshot(page, "transfer_prefill")
    print("\n" + "═" * 72)
    print("  FUND TRANSFER — READ BACK FROM THE FORM")
    print("═" * 72)
    for line in lines:
        print(f"  {line}")
    print("═" * 72)

    if dry_run:
        cp.ask_human("DRY RUN — Initiate will not be clicked. Check the browser.")
        return False
    if input("Type 'yes' to initiate, anything else to skip: ").strip().lower() != "yes":
        print("  Not initiated.")
        return False

    button = page.get_by_role("button", name="Initiate", exact=True)
    if button.count() != 1:
        raise RuntimeError(f"Expected one Initiate button, found {button.count()}.")
    if not button.is_enabled():
        raise RuntimeError("Initiate is greyed out — the portal hasn't accepted the form. "
                           "Check for red messages in the browser.")
    button.click()
    return handle_confirm_popup(page, account, amount)


# ── Run ───────────────────────────────────────────────────────────────────────

def _new_page(p):
    browser = p.chromium.launch(headless=False)
    context = browser.new_context()
    page = context.new_page()
    page.set_default_timeout(30_000)
    return browser, context, page


def _fail(page, e, label: str, done: list):
    log.error(f"{type(e).__name__}: {str(e)[:400]}")
    cp.screenshot(page, label)
    if done:
        print("\n  Already initiated before the error:")
        for d in done:
            print(f"    • {d['label']}")
    print("\n  Browser left open so you can see where it stopped.")
    input("  Press Enter to close … ")


def run_initiator(mode: str, queue: list, dry_run: bool) -> list:
    """Initiator session: returns the transfers it initiated, then closes the browser."""
    creds = cp.get_creds("initiator")
    done = []
    with sync_playwright() as p:
        browser, context, page = _new_page(p)
        try:
            cp.login(page, "initiator", creds)
            balance = cp.get_account_balance(page)
            print(f"\n💰 Available balance: {cp.npr(balance)}\n")

            if mode == "existing":
                while True:
                    cp.open_fund_transfer(page)
                    debtor, debtor_name = cp.select_only_debtor(page)
                    r = choose_existing(list_existing(page))
                    if r is None:
                        break
                    amount, remark = ask_amount(balance=balance), ask_remark()
                    tick_recipient(page, r)
                    shown = fill_amount_remark(page, amount, remark)
                    lines = [f"From   : {debtor}  {debtor_name}",
                             f"To     : {r['name']}",
                             f"         {r['account']}  ({r['bank']})",
                             f"Amount : {cp.npr(shown)}",
                             f"Remark : {remark}",
                             balance_line(shown, balance)]
                    if confirm_and_initiate(page, lines, r["account"], shown, dry_run):
                        done.append({"label": f"{r['name']} ({r['account']})  {cp.npr(shown)}",
                                     "account": r["account"], "amount": shown})
                    if input("\nAnother transfer? [y/N]: ").strip().lower() != "y":
                        break
            else:
                for i, t in enumerate(queue):
                    print(f"\n── Sheet row {t['row_no']}: {t['name']} ──")
                    cp.open_fund_transfer(page)
                    debtor, debtor_name = cp.select_only_debtor(page)
                    remark = t["remark"] or ask_remark()
                    print(f"  Sheet amount: {cp.npr(t['amount'])}  |  balance: {cp.npr(balance)}")
                    t["amount"] = ask_amount(default=t["amount"], balance=balance)
                    bank_shown = fill_manual(page, t)
                    shown = fill_amount_remark(page, t["amount"], remark)
                    lines = [f"From   : {debtor}  {debtor_name}",
                             f"To     : {t['name']}",
                             f"         {t['account']}  ({bank_shown})",
                             f"Amount : {cp.npr(shown)}",
                             f"Remark : {remark}",
                             balance_line(shown, balance)]
                    if confirm_and_initiate(page, lines, t["account"], shown, dry_run):
                        done.append({"label": f"row {t['row_no']}: {t['name']} ({t['account']})  {cp.npr(shown)}",
                                     "account": t["account"], "amount": shown})
                    elif not dry_run and i < len(queue) - 1:
                        if input("Continue with the remaining rows? [y/N]: ").strip().lower() != "y":
                            break

            print("\n" + "═" * 72)
            print(f"  {len(done)} transfer(s) initiated — awaiting approval:")
            for d in done:
                print(f"    • {d['label']}")
            if done:
                expiry = (datetime.now() + timedelta(days=3)).strftime("%A %d %B")
                print(f"  These expire if not approved by {expiry}.")
            print("═" * 72)
            log.info("Closing the initiator browser …")

        except (PWTimeout, RuntimeError) as e:
            _fail(page, e, "transfer_error", done)
            raise
        finally:
            context.close()
            browser.close()
    return done


# ── Approver ──────────────────────────────────────────────────────────────────

def _details_footer(page):
    """Footer of the open View Details window (the one holding Approve)."""
    return page.locator(".modal-footer").filter(
        has=page.get_by_role("button", name="Approve", exact=True)).last


def _pending_rows(page) -> list:
    """(key, View-Details button) for each row in the pending list. The key is
    the row's full text, joined across AG Grid's pinned/centre containers."""
    buttons = page.get_by_role("button", name="View Details", exact=True)
    rows = []
    for i in range(buttons.count()):
        btn = buttons.nth(i)
        row = btn.locator("xpath=ancestor::div[contains(@class,'ag-row')][1]")
        idx = row.get_attribute("row-index")
        grid = btn.locator("xpath=ancestor::div[contains(@class,'ag-root')][1]")
        parts = grid.locator(f'.ag-row[row-index="{idx}"]')
        key = " | ".join(" ".join(parts.nth(j).inner_text().split()) for j in range(parts.count()))
        rows.append((key, btn))
    return rows


def _read_details(page) -> str:
    _details_footer(page).wait_for(state="visible", timeout=20_000)
    page.wait_for_timeout(1500)
    body = page.locator(".modal-body").filter(has_text="Credit Information").last
    return body.inner_text()


def _show_details(text: str):
    count = re.search(r"Total Batch Count:\s*(\d+)", text)
    total = re.search(r"Total Amount:\s*NPR\s*([\d,.]+)", text)
    remark = re.search(r"Remarks\s*\n\s*(.+)", text)
    print("\n" + "═" * 72)
    print("  PENDING TRANSFER — DETAILS")
    print("═" * 72)
    print(f"  Transactions : {count.group(1) if count else '?'}")
    print(f"  Total        : NPR {total.group(1) if total else '?'}")
    print(f"  Remarks      : {remark.group(1).strip() if remark else '?'}")
    for line in text.split("Credit Information", 1)[-1].splitlines():
        if re.search(r"\d{6,}", line):                 # creditor rows carry account numbers
            print(f"    {line.strip()}")
    print("═" * 72)


def _close_details(page):
    footer = _details_footer(page)
    if not footer.is_visible():
        return
    page.keyboard.press("Escape")
    page.wait_for_timeout(800)
    if footer.is_visible():
        closer = page.locator(".modal-header .btn-close, .modal-header button, [aria-label='Close']")
        if closer.count():
            closer.last.click()
            page.wait_for_timeout(800)
    if footer.is_visible():
        cp.ask_human("Close the details window in the browser.")

def _approve_with_2fa(page) -> bool:
    """Click Approve, wait for the 2FA box, THEN ask for the code, type it,
    and click Verify. An empty code skips (the 2FA box is closed unused)."""
    otp = page.locator("#otpCode input")
    verify = page.locator('form.center-div button[type="submit"]')

    _details_footer(page).get_by_role("button", name="Approve", exact=True).click()
    log.info("Clicked Approve — waiting for the 2FA box …")
    try:
        otp.first.wait_for(state="visible", timeout=15_000)
    except PWTimeout:
        raise RuntimeError("The 2FA box didn't appear after clicking Approve.")
    if otp.count() != 6:
        raise RuntimeError(f"Expected 6 OTP boxes, found {otp.count()}.")

    for attempt in range(1, 4):
        code = input("\n🔐 2FA box is open. Enter the approver's 6-digit code "
                     "(Enter to skip): ").strip()
        if not code:
            page.keyboard.press("Escape")
            page.wait_for_timeout(800)
            if otp.first.is_visible():
                cp.ask_human("Close the 2FA box in the browser (not approved).")
            return False
        if not (code.isdigit() and len(code) == 6):
            print("  ⚠  That isn't a 6-digit code.")
            continue

        for i, digit in enumerate(code):
            otp.nth(i).click()
            otp.nth(i).fill("")
            otp.nth(i).type(digit, delay=80)
        typed = "".join(otp.nth(i).input_value() for i in range(6))
        if typed != code:
            raise RuntimeError(f"The 2FA boxes show '{typed}', expected '{code}'.")
        log.info("Entered 2FA code")

        if verify.count() and verify.last.is_enabled():
            verify.last.click()
        else:
            otp.nth(5).press("Enter")                 # submit the form instead
        log.info("Clicked Verify")

        try:
            otp.first.wait_for(state="hidden", timeout=20_000)
        except PWTimeout:
            log.warning(f"2FA not accepted (attempt {attempt}/3) — try a fresh code.")
            continue
        page.wait_for_timeout(3000)
        cp.screenshot(page, "approver_approved")
        toast = page.locator("[role='alert'], .Toastify__toast, .toast")
        if toast.count() and toast.first.is_visible():
            log.info(f"Portal says: {toast.first.inner_text().strip()[:200]}")
        return True
    raise RuntimeError("2FA failed three times — nothing more was approved.")


def run_approver(done: list):
    """Approver: Fund Transfer → View Details → check → Approve → 2FA.
    With `done` (this run's transfers), only those are offered and each must
    match on creditor account AND amount. With an empty `done`
    (--approver-only), every pending transfer is offered one at a time."""
    creds = cp.get_creds("approver")
    expected = list(done)
    approved, seen = [], set()

    with sync_playwright() as p:
        browser, context, page = _new_page(p)
        try:
            cp.login(page, "approver", creds)
            while True:
                cp.open_fund_transfer(page, expect_form=False)
                page.wait_for_selector("text=/Entries Found/", timeout=30_000)
                page.wait_for_timeout(1500)
                rows = [(k, b) for k, b in _pending_rows(page) if k not in seen]
                if not rows:
                    break
                key, button = rows[0]
                seen.add(key)
                button.click()
                log.info("Clicked View Details")
                text = _read_details(page)

                match = None
                if expected:
                    for d in expected:
                        if d["account"] in text and cp.npr(d["amount"])[4:] in text \
                                and re.search(r"Total Batch Count:\s*1\b", text):
                            match = d
                            break
                    if match is None:
                        log.info("Pending transfer not from this run — skipping it.")
                        _close_details(page)
                        continue

                _show_details(text)
                if match:
                    print(f"  ✓ Matches what was initiated: {match['label']}")
                cp.screenshot(page, "approver_details")

                if _approve_with_2fa(page):
                    approved.append(match["label"] if match else key[:100])
                    if match:
                        expected.remove(match)
                    log.info("Approved ✓")
                else:
                    print("  Skipped — not approved.")
                _close_details(page)
                if done and not expected:
                    break

            print("\n" + "═" * 72)
            print(f"  {len(approved)} transfer(s) approved:")
            for a in approved:
                print(f"    • {a}")
            for d in expected:
                print(f"  ⚠  NOT approved (still pending): {d['label']}")
            print("═" * 72)
            time.sleep(6)
            log.info("Closing the approver browser …")
            time.sleep(5)

        except (PWTimeout, RuntimeError) as e:
            _fail(page, e, "approver_error", [])
            raise
        finally:
            context.close()
            browser.close()


def main():
    cp.setup_logging()
    parser = argparse.ArgumentParser(description="CorporatePAY fund transfer — initiate")
    account_group = parser.add_mutually_exclusive_group()
    account_group.add_argument("--account", choices=["divine", "emiratesgold"],
                               help="select an account without prompting")
    account_group.add_argument("--env", help="env file to load without prompting")
    parser.add_argument("--mode", choices=["existing", "manual", "csv"], default=None)
    parser.add_argument("--csv", default=None, help="manual mode: read a CSV instead of the sheet")
    parser.add_argument("--dry-run", action="store_true", help="fill everything, never click Initiate")
    parser.add_argument("--approver-only", action="store_true",
                        help="skip initiating; review all pending fund transfers for approval")
    args = parser.parse_args()

    title = "APPROVE" if args.approver_only else "INITIATE + APPROVE"
    print("\n══════════════════════════════════════════")
    print(f"  CorporatePAY — Fund Transfer: {title}")
    print("══════════════════════════════════════════\n")

    cp.load_env(args.env or cp.choose_account_env(args.account))
    cp.get_creds("initiator")
    cp.get_creds("approver")           # fail now, not after the initiator half

    if args.approver_only:
        run_approver([])
        return

    mode = args.mode
    if not mode:
        print("  [1] Saved recipient (choose from the portal's list)")
        print("  [2] New recipient details from the Google Sheet")
        print("  [3] New recipient details from a CSV file")
        mode = {"1": "existing", "2": "manual", "3": "csv"}.get(input("\nEnter 1, 2 or 3: ").strip())
        if not mode:
            print("Invalid choice.")
            sys.exit(1)

    # Manual mode reads and checks the sheet BEFORE logging in, so a bad row
    # or a Google sign-in prompt never interrupts a live portal session.
    csv_path = args.csv
    if mode == "csv":
        default_csv = cp.HERE / "test_payment.csv"
        while not csv_path:
            raw = input(f"CSV file [Enter = {default_csv.name}, or drag in another file]: ")
            raw = raw.strip().strip("'\"").replace("\\ ", " ")
            path = Path(raw).expanduser() if raw else default_csv
            if path.is_file():
                print(f"  Using {path}")
                csv_path = str(path)
            else:
                print(f"  ⚠  File not found: {path}")
        mode = "manual"              # CSV rows go through the same manual-entry flow
    queue = pick_manual_rows(load_manual_rows(csv_path)) if mode == "manual" else []
    done = run_initiator(mode, queue, args.dry_run)

    if done:
        run_approver(done)
    else:
        print("\nNothing was initiated, so the approver login is skipped. "
              "(Use --approver-only to test it.)")


if __name__ == "__main__":
    main()