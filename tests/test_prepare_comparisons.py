import json
import sys

from time_machine import prepare_comparisons
import time_machine_server


def test_resume_keeps_complete_prefix_and_retries_incomplete(tmp_path, monkeypatch):
    (tmp_path / 'checkpoints').mkdir()
    output = tmp_path / 'comparisons.json'
    first = {'source': 'python', 'start_date': '2026-01-01', 'end_date': '2026-12-11',
             'risk_reward': 6, 'buffer_pct': 0.01, 'pnl_activation': 1000,
             'pnl_profit_step': 500, 'pnl_trail_step': 500, 'trail': True,
             'pnl_trail': False, 'operator': False, 'option_position': 'buy'}
    second = {**first, 'option_position': 'sell'}
    output.write_text(json.dumps({'start_date': first['start_date'], 'end_date': first['end_date'],
                                  'variants': [{'settings': first, 'trades': [], 'incomplete_option_prices': 0},
                                               {'settings': second, 'trades': [], 'incomplete_option_prices': 1}]}))
    calls = []

    def calculate(settings):
        calls.append(settings)
        return {'settings': {k: v for k, v in settings.items() if k != 'fetch_missing'},
                'trades': [], 'incomplete_option_prices': 0,
                'additional_opstra_requests': 0, 'warning': ''}

    monkeypatch.setattr(prepare_comparisons, 'ROOT', tmp_path)
    monkeypatch.setattr(prepare_comparisons, 'calculate', calculate)
    monkeypatch.setattr(sys, 'argv', ['prepare_comparisons', '2026-01-01', '2026-12-11', str(output), '--resume'])
    assert prepare_comparisons.main() == 0
    saved = json.loads(output.read_text())
    assert saved['completed'] == saved['total'] == 176
    assert len(calls) == 175 and calls[0]['option_position'] == 'sell'
    assert {(r['settings']['pnl_activation'], r['settings']['trail']) for r in saved['variants']} >= {
        (1500, True), (2500, True), (1500, False), (2500, False)}


def test_prepared_backtest_matches_risk_management_mode(tmp_path, monkeypatch):
    directory=tmp_path/'site-data'
    directory.mkdir()
    settings={'source':'python','option_position':'buy','trail':True,'operator':False,
              'risk_reward':6,'buffer_pct':0.01,'pnl_trail':False,'risk_management':True,
              'pnl_activation':1000,'pnl_profit_step':500,'pnl_trail_step':500,
              'start_date':'2026-01-01','end_date':'2026-12-11'}
    result={'settings':settings,'trades':[], 'incomplete_option_prices':0}
    (directory/'prepared-comparisons.json').write_text(json.dumps({'start_date':'2026-01-01',
        'end_date':'2026-12-11','variants':[result]}))
    monkeypatch.setattr(time_machine_server,'ROOT',tmp_path)
    assert time_machine_server.prepared_backtest({'start_date':'2026-01-01','end_date':'2026-12-11',
                                                   'risk_management':True}) is not None
    assert time_machine_server.prepared_backtest({'start_date':'2026-01-01','end_date':'2026-12-11',
                                                   'risk_management':False}) is None
