"""Browser regression for submitting pending public-report settings explicitly."""
import csv
import json
from pathlib import Path

import pytest

ROOT=Path(__file__).resolve().parents[1]


def test_public_grid_changes_only_after_run(tmp_path):
    playwright=pytest.importorskip('playwright.sync_api')
    published=json.loads((ROOT/'site-data/report.json').read_text())['variants']
    hedge=published['hedge_december']
    requests=[]
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        page=browser.new_page()
        errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        def route(request):
            url=request.request.url
            if '/site-data/report.json' in url:
                requests.append(url)
                request.fulfill(json={'variants':{'off':published['off'],'hedge_december':hedge}})
            elif url.endswith('/static/gj-logo.png'):
                request.fulfill(path=str(ROOT/'static/gj-logo.png'))
            else:
                request.fulfill(path=str(ROOT/'index.html'),content_type='text/html')
        page.route('https://report.test/**',route)
        page.goto('https://report.test/')
        assert not requests
        assert page.locator('#trades').inner_text()=='—'
        page.locator('#optionPosition').select_option('hedge')
        assert not requests
        assert page.locator('#trades').inner_text()=='—'
        # First submit must use edited values, not reset them to defaults.
        page.locator('#hedgePct').fill('25')
        page.locator('#run').click()
        page.wait_for_function("!document.getElementById('run').disabled")
        assert 'not available' in page.locator('#status').inner_text()
        assert page.locator('#hedgePct').input_value()=='25'
        page.locator('#hedgePct').fill('20')
        page.locator('#run').click()
        page.wait_for_function("document.getElementById('trades').textContent==='23'")
        grid=page.locator('#body').inner_html()
        pnl=page.locator('#pnl').inner_text()
        page.locator('#direction').select_option('BUY')
        page.locator('#savedBuffer').fill('0.02')
        page.locator('#savedTrail').uncheck()
        assert page.locator('#body').inner_html()==grid
        assert page.locator('#pnl').inner_text()==pnl
        # Downloads and pagination still reflect the last submitted direction.
        with page.expect_download() as download:page.locator('#download').click()
        path=tmp_path/'trades.csv';download.value.save_as(str(path))
        with path.open() as f:assert len(list(csv.DictReader(f)))==23
        page.locator('#pageSize').select_option('50')
        assert page.locator('#trades').inner_text()=='23'
        page.locator('#savedBuffer').fill('0.01')
        page.locator('#savedTrail').check()
        page.locator('#run').click()
        expected=sum(r['direction']=='BUY' for r in hedge['trades'])
        assert page.locator('#trades').inner_text()==str(expected)
        page.locator('#optionPosition').select_option('buy')
        assert page.locator('#trades').inner_text()==str(expected)
        page.locator('#savedReward').fill('99')
        page.locator('#run').click()
        assert 'not available' in page.locator('#status').inner_text()
        assert page.locator('#trades').inner_text()=='—'
        assert page.locator('#download').is_disabled()
        assert len(requests)==1
        assert not errors
        browser.close()
