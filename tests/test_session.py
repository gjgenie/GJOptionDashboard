import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from opstra_client import Client


def test_playwright_storage_state_limits_cookies_to_provider(tmp_path, monkeypatch):
    monkeypatch.delenv('OPSTRA_BEARER_TOKEN', raising=False)
    state = tmp_path / 'session.json'
    state.write_text(json.dumps({'cookies': [
        {'name': 'session', 'value': 'test', 'domain': '.definedge.com', 'path': '/', 'secure': True, 'expires': -1},
        {'name': 'unrelated', 'value': 'test', 'domain': '.example.com', 'path': '/', 'expires': -1},
    ]}))
    client = Client({'provider': {'base_url': 'https://opstra.definedge.com', 'playwright_storage_state': str(state)}})
    assert [c.name for c in client.session.cookies] == ['session']


def test_atm_selects_one_strike_and_requires_spot():
    from datetime import datetime, date
    from zoneinfo import ZoneInfo
    import pytest
    from csv_manager import extract
    dt = datetime(2026, 11, 20, 10, tzinfo=ZoneInfo('Asia/Kolkata'))
    payload = {'spotPrice': 105, 'iv': 2, 'optionchaindata': [
        {'Strikes': 110, 'CallLTP': 5, 'PutLTP': '-'},
        {'Strikes': 100, 'CallLTP': 0, 'PutLTP': 4},
    ]}
    rows = extract(payload, dt, 'NIFTY', date(2026, 11, 23), 'ATM')
    assert len(rows) == 1 and rows[0]['strike.Strikes'] == '100'
    assert rows[0]['strike.CallLTP'] == '0' and rows[0]['strike.PutLTP'] == '4'
    assert rows[0]['snapshot_row_count'] == '1' and rows[0]['meta.iv'] == '2'
    payload['spotPrice'] = 0
    with pytest.raises(ValueError, match='spot price'):
        extract(payload, dt, 'NIFTY', date(2026, 11, 23), 'ATM')
    del payload['spotPrice']
    with pytest.raises(ValueError, match='spot price'):
        extract(payload, dt, 'NIFTY', date(2026, 11, 23), 'ATM')
