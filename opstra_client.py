import json, os, random, tempfile, threading, time, uuid
from pathlib import Path
from urllib.parse import urlparse
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
import requests
from api_monitor import log

class StopCollection(Exception): pass

_RATE_LOCK = threading.Lock()
_RATE_STATE = Path('checkpoints/opstra_rate_limit.json')


def rate_limit_remaining():
    with _RATE_LOCK:
        try:
            with _RATE_STATE.open() as f: until=float(json.load(f)['retry_after_utc_epoch'])
        except (OSError,ValueError,KeyError,TypeError): return 0.0
        return max(0.0,until-time.time())


def remember_rate_limit(seconds):
    with _RATE_LOCK:
        until=time.time()+max(0.0,seconds)
        try:
            with _RATE_STATE.open() as f: until=max(until,float(json.load(f)['retry_after_utc_epoch']))
        except (OSError,ValueError,KeyError,TypeError): pass
        _RATE_STATE.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(dir=_RATE_STATE.parent,prefix='.rate-')
        try:
            with os.fdopen(fd,'w') as f:
                json.dump({'retry_after_utc_epoch':until},f);f.flush();os.fsync(f.fileno())
            os.replace(tmp,_RATE_STATE)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)


def retry_delay(response, retry):
    wait=2**retry+random.random()
    if response is not None and response.status_code==429:
        raw=response.headers.get('Retry-After','')
        try:wait=max(wait,float(raw))
        except ValueError:
            try:wait=max(wait,(parsedate_to_datetime(raw)-datetime.now(timezone.utc)).total_seconds())
            except (ValueError,TypeError,OverflowError):pass
    return wait

class Client:
    def __init__(self, config, cancel_event=None):
        self.config = config; self.session = requests.Session(); self.last = 0; self.cancel_event = cancel_event
        token = os.getenv('OPSTRA_BEARER_TOKEN')
        if token: self.session.headers['Authorization'] = 'Bearer ' + token
        state_path = config['provider'].get('playwright_storage_state')
        if state_path:
            with open(state_path, encoding='utf-8') as f:
                state = json.load(f)
            host = urlparse(config['provider']['base_url']).hostname
            if not host or not isinstance(state.get('cookies'), list):
                raise ValueError('Invalid provider URL or Playwright storage state')
            for cookie in state['cookies']:
                domain = cookie.get('domain', '').lstrip('.').lower()
                if not domain or not (host == domain or host.endswith('.' + domain)):
                    continue
                expiry = cookie.get('expires', -1)
                self.session.cookies.set(cookie['name'], cookie['value'], domain=cookie['domain'], path=cookie.get('path', '/'), secure=cookie.get('secure', False), expires=int(expiry) if expiry and expiry > 0 else None)

    def _wait(self, seconds):
        if self.cancel_event:
            if self.cancel_event.wait(max(0, seconds)):
                raise StopCollection('Collection cancelled')
        else:
            time.sleep(max(0, seconds))

    def fetch(self, dt, symbol, expiry):
        cfg = self.config; api = cfg['api']; provider = cfg['provider']
        if not provider['authorized_access_verified'] or not provider['collection_enabled']:
            raise StopCollection('Network disabled: provider authorization and collection must be explicitly configured')
        stamp = int(dt.timestamp()); exp = expiry.strftime('%d%b%Y').upper()
        url = provider['base_url'] + provider['endpoint'].format(timestamp=stamp, symbol=symbol, expiry=exp)
        for retry in range(int(api['max_retries']) + 1):
            if self.cancel_event and self.cancel_event.is_set(): raise StopCollection('Collection cancelled')
            remaining=rate_limit_remaining()
            if remaining>0:
                print(f'Rate-limit cooldown in effect; waiting {remaining:.0f} seconds before retrying.',flush=True)
                self._wait(remaining)
            delay = float(api['request_interval_seconds']) - (time.monotonic()-self.last)
            if delay > 0: self._wait(delay)
            started = time.monotonic(); status = ''; size = 0; strikes = ''; err = ''; outcome = 'error'; response = None
            try:
                self.last = time.monotonic()
                response = self.session.get(url, timeout=api['timeout_seconds'], allow_redirects=False)
                status = response.status_code; size = len(response.content)
                if status in (401, 403) or 300 <= status < 400 or 'text/html' in response.headers.get('Content-Type','').lower():
                    outcome = 'authentication'; raise StopCollection('Authentication or authorization failure; renew via provider-supported mechanism')
                if status == 404: outcome = 'missing'; return None
                if status == 429 or 500 <= status <= 599:
                    outcome = 'rate_limit' if status == 429 else 'server_error'
                    if status == 429: remember_rate_limit(retry_delay(response,retry))
                    if retry >= int(api['max_retries']): raise StopCollection(f'Persistent HTTP {status}')
                else:
                    response.raise_for_status()
                    try: payload = response.json()
                    except ValueError: outcome = 'invalid_json'; return None
                    if not isinstance(payload, dict) or not isinstance(payload.get('optionchaindata'), list) or not payload['optionchaindata']:
                        outcome = 'empty_or_invalid'; return None
                    strikes = len(payload['optionchaindata']); outcome = 'success'; return payload
            except requests.RequestException as exc:
                # Do not log exception text, URLs, or headers that might contain secrets.
                err = type(exc).__name__
                if retry >= int(api['max_retries']): raise StopCollection('Network retries exhausted') from exc
            finally:
                log('logs/api_requests.csv', request_id=str(uuid.uuid4()), requested_timestamp=stamp, trading_date=dt.date(), trading_time=dt.time(), symbol=symbol, expiry=expiry.isoformat(), http_status=status, response_time_ms=round((time.monotonic()-started)*1000, 2), response_size_bytes=size, strikes_received=strikes, status=outcome, retry_number=retry, error_message=err)
            wait=rate_limit_remaining() if response is not None and response.status_code==429 else retry_delay(response,retry)
            self._wait(wait)
