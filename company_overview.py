"""On-demand 회사 업무총괄 login. No credentials, SMS bodies or codes in receipts."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import time

import ego_report_session
import office_current_task
import office_fastlane
import office_notifications

ROOT = Path(__file__).resolve().parent
DB = ROOT / 'office.db'
PRIVATE = ROOT / 'local_backups' / 'company-overview'
SITE = 'https://song.bbnn.kr'
# Never return an autofilled value (Chromium can hide it until the first click).
STATE = r"""() => {
    if (location.origin !== 'https://song.bbnn.kr') return 'wrong_origin';
    const visible = e => e && e.getClientRects().length && !e.disabled;
    const text = document.body?.innerText || '';
    if (location.pathname !== '/login') {
        const heading = document.querySelector('h1')?.textContent.trim();
        const nav = [...document.querySelectorAll('nav a,aside a,header a')];
        const company = heading === '업무 총괄' && nav.some(a => a.innerText.includes('예산운영'))
            && nav.some(a => a.innerText.includes('인력운영'));
        return company && !document.querySelector('input[type=password]') ? 'authenticated' : 'inspect';
    }
    const otp = document.querySelector('input[placeholder="0000"][maxlength="4"]');
    if (visible(otp) && text.includes('문자로 받은 인증번호')) return 'challenge';
    const user = document.querySelector('input[autocomplete="username"]');
    const password = document.querySelector('input[autocomplete="current-password"]');
    if (!visible(user) || !visible(password)) return 'loading';
    const filled = e => !!e.value || e.matches(':-webkit-autofill');
    return filled(user) && filled(password) ? 'ready' : 'manual_login';
}"""

# Check the destination and the challenge again in the same document as the input.
FILL = r"""code => {
    if (location.origin !== 'https://song.bbnn.kr' || location.pathname !== '/login'
        || !document.body.innerText.includes('문자로 받은 인증번호')) return false;
    const fields = document.querySelectorAll('input[placeholder="0000"][maxlength="4"]');
    const field = fields[0];
    if (fields.length !== 1 || !field.getClientRects().length || field.disabled
        || field.value || field.inputMode !== 'numeric') return false;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(field,code);
    field.dispatchEvent(new Event('input',{bubbles:true}));
    field.dispatchEvent(new Event('change',{bubbles:true}));
    return field.value === code;
}"""


def _message(since):
    """Only a fresh, explicitly site-labelled SMS from the paired phone qualifies."""
    with closing(sqlite3.connect(DB.as_uri() + '?mode=ro', uri=True, timeout=3)) as conn:
        rows = conn.execute("""
            SELECT source, title, body FROM office_notifications
            WHERE origin='android_direct' AND superseded_by IS NULL
              AND received>=? AND coalesce(ingested,received)>=?
            ORDER BY received DESC LIMIT 50""", (since - 1, since)).fetchall()
    codes = set()
    masked = False
    for source, title, body in rows:
        if not office_notifications.source_allowed(source) or not re.fullmatch(
                r'메시지|메세지|문자|SMS|Messages|Google Messages', source, re.I):
            continue
        body = body or ''
        masked |= '민감한 알림 콘텐츠 숨김' in body
        # The sender also sends Bizhost challenges. Only [song] identifies this site.
        if '비앤앤컴퍼니' not in re.sub(r'\s+', '', (title or '') + body):
            continue
        if re.search(r'비즈호스트|관리자\s*허용\s*IP', body, re.I):
            continue
        codes.update(re.findall(r'\[song\][^\d]{0,60}(?<!\d)([0-9]{4})(?!\d)', body, re.I))
    if len(codes) == 1:
        return 'matched', codes.pop()
    if codes:
        return 'ambiguous', None
    return ('masked' if masked else 'waiting'), None


def _observe(page, transient, seconds):
    deadline = time.monotonic() + seconds
    while True:
        state = page.evaluate(STATE)
        if state not in transient or time.monotonic() >= deadline:
            return state
        time.sleep(.25)


def _login(page, check, folder):
    check()
    page.goto(SITE + '/')
    state = _observe(page, {'loading', 'manual_login', 'inspect'}, 5)
    if state != 'ready':
        return state
    check()
    # Atomic intent before any SMS-triggering click. Never replay after a timeout.
    with (folder / 'login.intent').open('x', encoding='ascii') as mark:
        since = time.time()
        mark.write(str(since))
    if page.evaluate(STATE) != 'ready':
        return 'check_login'
    page.get_by_role('button', name='로그인', exact=True).click()
    state = _observe(page, {'ready', 'loading', 'manual_login', 'inspect'}, 10)
    if state != 'challenge':
        return state if state in ('authenticated', 'wrong_origin', 'inspect') else 'check_login'
    # A hidden or unrelated alert may arrive before the site's own notification.
    # Keep the original cutoff; never request a replacement code.
    masked = False
    while time.time() - since < 45:
        page.session.checkpoint()
        state = page.evaluate(STATE)
        if state != 'challenge':
            return state
        outcome, code = _message(since)
        masked |= outcome == 'masked'
        if outcome == 'ambiguous':
            return 'manual_sms'
        if code:
            check()
            if not page.evaluate(FILL, code):
                return 'check_challenge'
            check()
            if page.evaluate(STATE) == 'challenge' and page.evaluate(
                    """() => { const e = document.querySelector('input[placeholder="0000"]');
                    return e?.value.length === 4 && !e.form?.querySelector('button[type=submit]')?.disabled; }"""):
                page.get_by_role('button', name='확인', exact=True).click()
            result = _observe(page, {'challenge', 'loading', 'inspect'}, 8)
            return 'check_challenge' if result == 'challenge' else result
        time.sleep(.6)
    if masked:
        (folder / 'notification-hidden').touch()
    return 'manual_sms'


def run(request_id):
    if not re.fullmatch('[0-9a-f]{32}', request_id):
        raise ValueError('Invalid Office request')
    current = office_current_task.require_current(request_id)
    goal = current['user_message']
    for entry in current.get('followups', []):
        if entry.get('kind') == 'message':
            goal = entry['message']
    if (not re.search(r'업무\s*총괄|song\.bbnn\.kr', goal, re.I)
            or re.search(r'로그아웃|로그인\s*(?:하지|금지|말고)|접속\s*(?:하지|금지|말고)|취소|중지', goal)):
        raise ValueError('업무총괄 요청을 확인하세요.')

    def check():
        live = office_current_task.require_current(request_id)
        if any(live.get(k) != current.get(k) for k in ('input_revision', 'thread_id', 'input_id')):
            raise ValueError('Current request changed')

    folder = PRIVATE / request_id
    folder.mkdir(parents=True, exist_ok=True)
    receipt = folder / 'overview.json'
    if receipt.exists():
        return dict(json.loads(receipt.read_text('utf8')), previous=True)
    # A previous process may still own the page. Never launch a second session.
    attempt = folder / 'login-session'
    attempt.mkdir(exist_ok=False)
    with office_fastlane.native_control(DB, request_id), \
            ego_report_session.Session(DB, request_id, attempt) as session:
        if not session.blank_available:
            raise ValueError('Existing page requires inspection')
        page = session.new_page()
        result = dict(space_id=session.space_id, page=page.label, state='opened')
        receipt.write_text(json.dumps(result), 'utf8')
        result['state'] = _login(page, check, folder)
        if (folder / 'notification-hidden').exists():
            result['reason'] = 'notification_hidden'
        receipt.write_text(json.dumps(result), 'utf8')
        # The caller uses the same page for the actual task, handoff or finish.
        return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--request-id', required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.request_id)))
    except Exception as exc:
        # Browser errors can contain form details. Do not print them.
        print(json.dumps(dict(state='inspect_existing_space', error=type(exc).__name__)))
        raise SystemExit(1) from None
