import json

import time_machine_server


def test_saved_backtest_is_reused_for_identical_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(time_machine_server, 'ROOT', tmp_path)
    result = {'settings': {'source': 'python', 'start_date': '2026-01-01',
                           'end_date': '2026-12-11'}, 'trades': [{'option_points': 5}]}
    time_machine_server.save_local_backtest(result)
    result['trades'][0]['option_points'] = 6
    time_machine_server.save_local_backtest(result)
    files = list((tmp_path / 'data/time_machine_saved_runs').glob('*.json'))
    assert len(files) == 1
    assert json.loads(files[0].read_text())['trades'][0]['option_points'] == 6
