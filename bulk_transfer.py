"""
CorporatePAY — Bulk Transfer / Salary Payment: INITIATE + APPROVE
=================================================================
connectIPS (Real-Time) → Bulk Transfer, or → Salary Payment. Both are the
same batch form: one batch, many payment lines, one 2FA code to approve the
lot. Choose which at the start (or --payment bulk / --payment salary).

Where the recipients come from (asked at the start, or --source):
  sheet   rows from the Google Sheet in CP_TRANSFER_SHEET_ID
  csv     rows from a CSV file (same columns as fund_transfer.py:
            Bank Code or Bank Name | Account Number | Account Name | Amount | Remark)
  type    typed into the terminal, one recipient at a time

Amounts over NPR 20,00,000 are split into 20-lakh payment lines to the same
account (35 lakh → 20 lakh + 15 lakh). Batch Amount and Batch Count are
worked out from the lines.

Flow: initiator login → account balance → choose where the recipients come
from → review the batch (you can change amounts) → fill Batch Information → add every line → check the portal's list
→ 'yes' → Initiate → Confirm → approve. If the initiator and approver are the
same login (Divine Silver), approval happens in the same session on the
Approve tab; otherwise a fresh browser logs in as the approver.

Only failures are screenshotted (in runs/). Anything you download in the
browser — e.g. the transaction details after approval — is saved to
downloads/ before the browser closes.

  python bulk_transfer.py                          # asks account, payment type, source
  python bulk_transfer.py --payment salary --source csv --csv salaries.csv --dry-run
  python bulk_transfer.py --payment bulk --approver-only   # approve pending batches
"""

import re
import sys
import argparse
from decimal import Decimal
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

import cp_common as cp
import fund_transfer as ft

log = cp.log

PAYMENT_TYPES = {
    "bulk":   {"route": cp.BULK_TRANSFER_ROUTE,  "name": "Bulk Transfer"},
    "salary": {"route": cp.SALARY_PAYMENT_ROUTE, "name": "Salary Payment"},
}
PAYMENT = PAYMENT_TYPES["bulk"]            # set in main()

cp.SUCCESS_SCREENSHOTS = False             # screenshots only when something fails


def open_payment_page(page, expect_form: bool = True):
    cp.open_batch_page(page, PAYMENT["route"], PAYMENT["name"], expect_form)


def approve_tab_selector() -> str:
    return f'a[href="#{PAYMENT["route"]}/approve"]'


# ── Building the batch (terminal only) ────────────────────────────────────────
DEFAULT_CSV = cp.HERE / "test_payment.csv"     # this folder's test_payment.csv


def ask_csv_path() -> str:
    """Enter = the default CSV; or drag in / type another file."""
    while True:
        raw = input(f"CSV file [Enter = {DEFAULT_CSV.name}, or drag in another file]: ")
        raw = raw.strip().strip("'\"").replace("\\ ", " ")
        path = Path(raw).expanduser() if raw else DEFAULT_CSV
        if path.is_file():
            print(f"  Using {path}")
            return str(path)
        print(f"  ⚠  File not found: {path}")


def typed_rows() -> list:
    """Recipients typed in the terminal, one at a time."""
    bank_codes = ft.load_bank_codes() if ft.BANK_CODES_FILE.exists() else {}
    rows = []
    print("\nEnter recipients one at a time. Amounts over 20 lakh are split automatically.")
    while True:
        print(f"\n── Recipient {len(rows) + 1} ──")
        bank_in = input("Bank code or bank name: ").strip()
        if bank_in.isdigit():
            code = ft.normalize_bank_code(bank_in)
            if code not in bank_codes:
                print(f"  ⚠  Bank code {code} isn't in {ft.BANK_CODES_FILE.name}.")
                continue
            bank = bank_codes[code]
            print(f"     → {bank}")
        else:
            bank = bank_in
        if not bank:
            continue
        account = input("Account number: ").strip()
        if not account.isdigit():
            print("  ⚠  Account number must be digits only.")
            continue
        name = input("Account name: ").strip()
        if not name:
            print("  ⚠  Account name is required.")
            continue
        amount = ft.ask_amount(limit=None)
        remark = ft.ask_remark()
        rows.append({"row_no": len(rows) + 1, "bank": bank, "account": account, "name": name,
                     "amount": amount, "remark": remark, "problem": None})
        if input("Add another recipient? [y/N]: ").strip().lower() != "y":
            return rows


def split_lines(rows: list) -> list:
    """One payment line per ≤20-lakh chunk: 35L → [20L, 15L] to the same account."""
    lines = []
    for t in rows:
        left = t["amount"]
        while left > 0:
            part = min(left, ft.MAX_PER_TXN)
            lines.append({**t, "amount": part})
            left -= part
    return lines


def batch_total(lines: list) -> Decimal:
    return sum((l["amount"] for l in lines), Decimal("0"))


def show_batch(rows: list, balance: Decimal) -> list:
    lines = split_lines(rows)
    total = batch_total(lines)
    print("\n" + "═" * 96)
    print(f"  {PAYMENT['name'].upper()} — REVIEW")
    print("═" * 96)
    for i, t in enumerate(rows, 1):
        parts = len(split_lines([t]))
        note = f"  → {parts} payments of max 20 lakh" if parts > 1 else ""
        print(f"  {i:>2}. {t['name'][:28]:<28}  {t['account']:>18}  {t['bank'][:24]:<24}"
              f"  {cp.npr(t['amount']):>18}{note}")
    print("─" * 96)
    print(f"  Batch Count  : {len(lines)} payment line(s)")
    print(f"  Batch Amount : {cp.npr(total)}")
    warn = "   ⚠ MORE THAN THE BALANCE" if total > balance else ""
    print(f"  Balance      : {cp.npr(balance)}{warn}")
    print("═" * 96)
    return lines


def review(rows: list, balance: Decimal):
    """Show the batch and the balance; let the user change amounts. Returns the
    lines, or None to quit."""
    while True:
        lines = show_batch(rows, balance)
        print("  Enter = continue   c = change amounts   q = quit")
        ans = input("  Your choice: ").strip().lower()
        if ans in ("", "yes", "y"):
            if batch_total(lines) > balance and input(
                    "  ⚠  The batch is more than the balance. Continue anyway? [y/N]: "
            ).strip().lower() != "y":
                continue
            return lines
        if ans == "q":
            return None
        if ans == "c":
            print("\n  Type a new amount for each recipient, or press Enter to keep it.")
            for i, t in enumerate(rows, 1):
                print(f"\n  {i}. {t['name']} ({t['account']})")
                t["amount"] = ft.ask_amount(default=t["amount"], limit=None)
            continue
        print("  ⚠  Press Enter, or type c or q.")


# ── Portal: initiation ────────────────────────────────────────────────────────

def fill_batch_info(page, total: Decimal, count: int):
    debtor, debtor_name = cp.select_only_debtor(page)

    amount_field = cp.field_by_label(page, "Batch Amount")
    if amount_field is None:
        raise RuntimeError("Couldn't find the Batch Amount field.")
    cp.type_into(page, amount_field, f"{total:.2f}")
    if cp.amount_shown(amount_field) != total:
        raise RuntimeError(f"Batch Amount shows '{amount_field.input_value()}', expected {total:.2f}.")

    count_field = cp.field_by_label(page, "Batch Count")
    if count_field is None:
        raise RuntimeError("Couldn't find the Batch Count field.")
    cp.type_into(page, count_field, f"0{count}")         # "02", as typed by hand; portal reads it as 2
    shown = re.sub(r"\D", "", count_field.input_value())
    if int(shown or 0) != count:
        raise RuntimeError(f"Batch Count shows '{count_field.input_value()}', expected {count}.")
    log.info(f"Batch: {count} line(s), {cp.npr(total)}")
    return debtor, debtor_name


# Shown by the portal while the added lines don't yet add up to the Batch
# Count/Amount — expected until the last line is in, so not an error then.
RUNNING_TOTAL_MSGS = ("Transaction Batch Count are not equal",
                      "Transaction Batch Amount are not equal")


def _portal_totals(page):
    """(count, amount) from the 'Total Batch Count: N  Total Amount: X' line, or None."""
    flat = page.locator("main").inner_text().replace(",", "")
    m_count = re.search(r"Total Batch Count:\s*(\d+)", flat)
    m_total = re.search(r"Total Amount:\s*(?:NPR\s*)?([\d.]+)", flat)
    if m_count and m_total:
        return int(m_count.group(1)), Decimal(m_total.group(1))
    return None


def add_line(page, i: int, n: int, line: dict, running: Decimal):
    """Add one line, then check the portal's running totals went up to
    i lines / `running` (the sum of lines 1..i)."""
    log.info(f"Adding line {i}/{n}: {line['name']} ({line['account']}) {cp.npr(line['amount'])}")
    ft.fill_manual(page, line)                              # bank, account number, account name
    ft.fill_amount_remark(page, line["amount"], line["remark"])
    page.get_by_role("button", name="Add", exact=True).click()
    page.wait_for_timeout(1500)

    errors = [e.inner_text().strip() for e in page.locator("span.error:visible").all()]
    errors = [e for e in errors if e and e not in RUNNING_TOTAL_MSGS]
    if errors:
        raise RuntimeError(f"The portal didn't accept line {i}: {errors}")
    acct = cp.field_by_label(page, ft.ACCT_LABELS)
    if acct is not None and acct.input_value().strip():
        raise RuntimeError(f"The form wasn't cleared after adding line {i} — check the browser.")

    totals = _portal_totals(page)
    if totals and totals != (i, running):
        raise RuntimeError(f"After line {i} the portal shows {totals[0]} line(s) / "
                           f"NPR {totals[1]:,.2f}; expected {i} / NPR {running:,.2f}.")


def verify_added(page, lines: list):
    """Every account must be listed; if the portal shows running totals, they must match."""
    text = page.locator("main").inner_text()
    flat = text.replace(",", "")
    m_count = re.search(r"Total Batch Count:\s*(\d+)", flat)
    m_total = re.search(r"Total Amount:\s*(?:NPR\s*)?([\d.]+)", flat)
    if m_count and m_total:
        got_count, got_total = int(m_count.group(1)), Decimal(m_total.group(1))
        if got_count != len(lines) or got_total != batch_total(lines):
            raise RuntimeError(f"Portal totals are {got_count} lines / NPR {got_total:,.2f}, "
                               f"expected {len(lines)} / NPR {batch_total(lines):,.2f}.")
        log.info("Portal totals match ✓")
    missing = sorted({l["account"] for l in lines if l["account"] not in text})
    if missing:
        raise RuntimeError(f"These accounts aren't in the added list: {missing}")
    still = [m for m in RUNNING_TOTAL_MSGS if page.locator(f"text={m}").first.is_visible()]
    if still:
        raise RuntimeError(f"All lines are added but the portal still says: {still}")


def confirm_popup(page, lines: list) -> bool:
    """The pop-up after Initiate: Debit Information (Batch Count, Batch Amount,
    Charge, Total) and a per-account validation table with Success/Failed
    counts. Confirm only if it shows OUR batch and every account validated."""
    total = batch_total(lines)
    confirm_btn = page.get_by_role("button", name="Confirm", exact=True)
    # try:
    #     confirm_btn.first.wait_for(state="visible", timeout=20_000)
    # except PWTimeout:
    #     raise RuntimeError("The confirmation pop-up didn't appear after Initiate — "
    #                        "check the browser for a red validation message.")
        # The portal can be slow to open this pop-up. Look every 2 seconds for up
    # to 2 minutes, but stop straight away if it shows a red error instead.
    for attempt in range(1, 61):
        if confirm_btn.count() and confirm_btn.first.is_visible():
            break
        errors = [e.inner_text().strip() for e in page.locator("span.error:visible").all()]
        errors = [e for e in errors if e and e not in RUNNING_TOTAL_MSGS]
        if errors:
            raise RuntimeError(f"The portal showed an error after Initiate: {errors}")
        if attempt % 5 == 0:
            log.info(f"Still waiting for the confirmation pop-up … ({attempt * 2}s)")
        page.wait_for_timeout(2000)
    else:
        raise RuntimeError("The confirmation pop-up didn't appear within 2 minutes — "
                           "check the browser.")
    log.info("Confirmation pop-up is open")
    modal = page.locator(".modal__content, .modal-content").filter(has=confirm_btn).last

    # The portal validates each account; wait until the counts are filled in
    text = ""
    # for _ in range(30):
    #     text = modal.inner_text()
    #     if re.search(r"Failed Count:\s*\d+", text):
    #         break
    #     page.wait_for_timeout(1000)

    # The pop-up opens with empty counts (0/0) and fills the table in as the
    # portal validates each account. Wait until every line has a result.
    for _ in range(60):
        text = modal.inner_text()
        ok = re.search(r"Success Count:\s*(\d+)", text)
        bad = re.search(r"Failed Count:\s*(\d+)", text)
        finished = ok and bad and int(ok.group(1)) + int(bad.group(1)) >= len(lines)
        if finished and all(l["account"] in text for l in lines):
            break
        page.wait_for_timeout(1000)

    problems = []
    if cp.npr(total)[4:] not in text:
        problems.append(f"batch amount {cp.npr(total)} not shown")
    m_count = re.search(r"Batch Count\s*0*(\d+)", text)
    if not m_count or int(m_count.group(1)) != len(lines):
        problems.append(f"batch count isn't {len(lines)}")
    missing = sorted({l["account"] for l in lines if l["account"] not in text})
    if missing:
        problems.append(f"accounts not listed: {missing}")
    if problems:
        raise RuntimeError("Not confirming — the pop-up doesn't match the batch: "
                           + "; ".join(problems))

    charge = re.search(r"Charge Amount\s*NPR\s*([\d,.]+)", text)
    grand = re.search(r"Total Amount\s*NPR\s*([\d,.]+)", text)
    ok = re.search(r"Success Count:\s*(\d+)", text)
    failed = re.search(r"Failed Count:\s*(\d+)", text)
    print(f"\n  Portal: batch {cp.npr(total)}, charge NPR {charge.group(1) if charge else '?'}, "
          f"total debit NPR {grand.group(1) if grand else '?'}")
    print(f"  Validation: {ok.group(1) if ok else '?'} validated, "
          f"{failed.group(1) if failed else '?'} failed (of {len(lines)})")

    all_valid = bool(ok and failed and int(failed.group(1)) == 0
                     and int(ok.group(1)) == len(lines))
    if not all_valid:
        table = text.split("Transaction Information", 1)[-1].split("Total Count", 1)[0]
        print("\n⚠️  NOT EVERY ACCOUNT VALIDATED:")
        for row in table.splitlines():
            if row.strip() and "Export as Excel" not in row:
                print(f"   {row.strip()}")
        if input("   Confirm anyway? [y/N]: ").strip().lower() != "y":
            modal.get_by_role("button", name="Cancel", exact=True).first.click()
            print("  Cancelled in the pop-up — not initiated.")
            return False

    # Any warning box above "Debit Information" (as in Fund Transfer)
    body = modal.locator(".modal-body").first
    body_text = body.inner_text() if body.count() else text
    # warning = body_text.split("Debit Information")[0].strip()
    warning = body_text.split("Debit Information")[0]
    # The blue box the bulk pop-up always shows is a note, not a warning
    warning = warning.replace("Please verify the account validation status before proceeding.", "").strip()
    if warning:
        print(f"\n⚠️  PORTAL WARNING:\n   {warning}")
        if input("   Confirm anyway? [y/N]: ").strip().lower() != "y":
            modal.get_by_role("button", name="Cancel", exact=True).first.click()
            print("  Cancelled in the pop-up — not initiated.")
            return False

    modal.get_by_role("button", name="Confirm", exact=True).first.click()
    log.info("Clicked Confirm")
    try:
        confirm_btn.first.wait_for(state="hidden", timeout=30_000)
    except PWTimeout:
        raise RuntimeError("The pop-up didn't close after Confirm — check the browser.")
    page.wait_for_timeout(2500)
    log.info("Batch initiated ✓")
    return True


def initiate(page, lines: list, debtor: str, debtor_name: str, dry_run: bool) -> bool:
    total = batch_total(lines)
    print("\n" + "═" * 72)
    print(f"  {PAYMENT['name'].upper()} — READY TO INITIATE")
    print("═" * 72)
    print(f"  From  : {debtor}  {debtor_name}")
    for i, l in enumerate(lines, 1):
        print(f"  {i:>2}. {l['name'][:26]:<26} {l['account']:>18}  {cp.npr(l['amount'])}")
    print(f"  Total : {cp.npr(total)} in {len(lines)} line(s)")
    print("═" * 72)

    if dry_run:
        cp.ask_human("DRY RUN — Initiate will not be clicked. Check the browser.")
        return False
    if input("Type 'yes' to initiate, anything else to stop: ").strip().lower() != "yes":
        print("  Not initiated.")
        return False

    button = page.get_by_role("button", name="Initiate", exact=True)
    if button.count() != 1:
        raise RuntimeError(f"Expected one Initiate button, found {button.count()}.")
    if not button.is_enabled():
        raise RuntimeError("Initiate is greyed out — the portal hasn't accepted the batch.")
    button.click()
    return confirm_popup(page, lines)


# ── Portal: approval ──────────────────────────────────────────────────────────

def open_approve_list(page):
    open_payment_page(page, expect_form=False)
    tab = page.locator(approve_tab_selector())
    if tab.count() and tab.first.is_visible():
        tab.first.click()
        log.info("Opened the Approve tab")
    page.wait_for_selector("text=/Entries Found/", timeout=30_000)
    page.wait_for_timeout(1500)


def _matches(text: str, lines: list) -> bool:
    return bool(re.search(rf"Total Batch Count:\s*{len(lines)}\b", text)) \
        and cp.npr(batch_total(lines))[4:] in text \
        and all(l["account"] in text for l in lines)


def approve(page, lines):
    """With `lines`: find and approve that batch only. Without: offer every pending batch."""
    seen, approved = set(), 0
    while True:
        open_approve_list(page)
        rows = [(k, b) for k, b in ft._pending_rows(page) if k not in seen]
        if not rows:
            break
        key, button = rows[0]
        seen.add(key)
        button.click()
        log.info("Clicked View Details")
        text = ft._read_details(page)

        if lines and not _matches(text, lines):
            log.info("Pending batch isn't the one just initiated — skipping it.")
            ft._close_details(page)
            continue

        ft._show_details(text)
        if lines:
            print("  ✓ Matches the batch just initiated (count, total, every account).")
        if ft._approve_with_2fa(page):
            approved += 1
            log.info("Approved ✓")
        else:
            print("  Skipped — not approved.")
        ft._close_details(page)
        if lines:
            break

    print("\n" + "═" * 72)
    print(f"  {approved} {PAYMENT['name']} batch(es) approved.")
    if lines and not approved:
        expiry = (datetime.now() + timedelta(days=3)).strftime("%A %d %B")
        print(f"  ⚠  The batch is still pending — approve it by {expiry}.")
    print("═" * 72)
    return approved


def offer_download(page, keeper):
    """Leave the browser open so the transaction details can be downloaded by
    hand; whatever is downloaded is copied to downloads/ before closing."""
    print("\n📥 To keep the transaction details, download them in the browser now.")
    input(f"   Press Enter when you're done (or to skip) … ")
    page.wait_for_timeout(1000)
    saved = keeper.save_all()
    if saved:
        print(f"   Saved {len(saved)} file(s) to {cp.DOWNLOADS_DIR}")


# ── Run ───────────────────────────────────────────────────────────────────────

def choose_rows(args) -> list:
    """Where the recipients come from — asked after the balance is shown."""
    source = args.source or ("csv" if args.csv else None)
    if not source:
        print("\n  [1] Recipients from the Google Sheet")
        print("  [2] Recipients from a CSV file")
        print("  [3] Type recipients in here")
        while not source:
            source = {"1": "sheet", "2": "csv", "3": "type"}.get(input("\nEnter 1, 2 or 3: ").strip())
    if source == "type":
        return typed_rows()
    csv_path = (args.csv or ask_csv_path()) if source == "csv" else None
    rows = ft.pick_manual_rows(ft.load_manual_rows(csv_path, limit=None))
    for t in rows:
        if not t["remark"]:
            print(f"\nRow {t['row_no']} ({t['name']}) has no remark.")
            t["remark"] = ft.ask_remark()
    return rows


def _new_page(p):
    """Browser + context + page, with downloads kept (see cp.DownloadKeeper)."""
    browser = p.chromium.launch(headless=False)
    context = browser.new_context(accept_downloads=True)
    keeper = cp.DownloadKeeper(context)
    page = context.new_page()
    page.set_default_timeout(30_000)
    return browser, context, page, keeper


def run(args):
    init, appr = cp.get_creds("initiator"), cp.get_creds("approver")
    same_login = init["username"] == appr["username"]
    lines, initiated = None, False

    with sync_playwright() as p:
        browser, context, page, keeper = _new_page(p)
        try:
            cp.login(page, "initiator", init)
            balance = cp.get_account_balance(page)
            print(f"\n💰 Available balance: {cp.npr(balance)}")

            rows = choose_rows(args)
            lines = review(rows, balance)
            if lines is None:
                print("Stopped — nothing was filled in.")
                return

            open_payment_page(page)
            debtor, debtor_name = fill_batch_info(page, batch_total(lines), len(lines))
            running = Decimal("0")
            for i, line in enumerate(lines, 1):
                running += line["amount"]
                add_line(page, i, len(lines), line, running)
            verify_added(page, lines)

            initiated = initiate(page, lines, debtor, debtor_name, args.dry_run)
            if initiated and same_login:
                log.info("Initiator and approver are the same login — approving in this session.")
                if approve(page, lines):
                    offer_download(page, keeper)
        except (PWTimeout, RuntimeError) as e:
            ft._fail(page, e, "bulk_error", [])
            raise
        finally:
            keeper.save_all()
            context.close()
            browser.close()

    if initiated and not same_login:
        run_approver(lines)


def run_approver(lines):
    appr = cp.get_creds("approver")
    with sync_playwright() as p:
        browser, context, page, keeper = _new_page(p)
        try:
            cp.login(page, "approver", appr)
            if approve(page, lines):
                offer_download(page, keeper)
        except (PWTimeout, RuntimeError) as e:
            ft._fail(page, e, "bulk_approver_error", [])
            raise
        finally:
            keeper.save_all()
            context.close()
            browser.close()


def main():
    global PAYMENT
    cp.setup_logging()
    parser = argparse.ArgumentParser(
        description="CorporatePAY Bulk Transfer / Salary Payment — initiate + approve")
    account_group = parser.add_mutually_exclusive_group()
    account_group.add_argument("--account", choices=["divine", "emiratesgold"],
                               help="select an account without prompting")
    account_group.add_argument("--env", help="env file to load without prompting")
    parser.add_argument("--payment", choices=list(PAYMENT_TYPES), default=None,
                        help="bulk = Bulk Transfer, salary = Salary Payment")
    parser.add_argument("--source", choices=["sheet", "csv", "type"], default=None,
                        help="where the recipients come from (asked after the balance if left out)")
    parser.add_argument("--csv", default=None, help="CSV file (implies --source csv)")
    parser.add_argument("--dry-run", action="store_true",
                        help="fill the whole batch, never click Initiate")
    parser.add_argument("--approver-only", action="store_true",
                        help="skip initiating; review ALL pending batches of this type for approval")
    args = parser.parse_args()

    print("\n══════════════════════════════════════════")
    print("  CorporatePAY — Batch Payments")
    print("══════════════════════════════════════════\n")

    cp.load_env(args.env or cp.choose_account_env(args.account))
    cp.get_creds("initiator")
    cp.get_creds("approver")

    kind = args.payment
    if not kind:
        print("\nWhich payment?")
        print("  [1] Bulk Transfer")
        print("  [2] Salary Payment")
        while not kind:
            kind = {"1": "bulk", "2": "salary"}.get(input("Enter 1 or 2: ").strip())
    PAYMENT = PAYMENT_TYPES[kind]
    mode = "APPROVE" if args.approver_only else "INITIATE + APPROVE"
    log.info(f"{PAYMENT['name']} — {mode}")

    if args.approver_only:
        run_approver(None)
        return
    run(args)


if __name__ == "__main__":
    main()