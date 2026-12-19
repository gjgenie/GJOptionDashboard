"""Weekday report filters apply on submit, using IST entry dates."""
import csv
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('dashboard',['index','icecream'])
def test_weekdays_pending_empty_selection_and_weekend_exclusion(dashboard,tmp_path):
    playwright=pytest.importorskip('playwright.sync_api')
    dates=['2026-12-04','2026-12-07','2026-12-08','2026-12-12','2026-12-13']
    rows=[dict(entry_time=d+' 10:00:00',exit_time=d+' 11:00:00',direction='BUY',option_points='10',lot_size=65,status='Complete',option_position='buy',expiry='2026-12-22',entry_strike='25000',option_type='CE') for d in dates]
    settings=dict(source='python',option_position='buy',start_date='2026-01-01',end_date='2026-12-16',trail=True,operator=False,risk_reward=6,buffer_pct=.01,pnl_trail=False,risk_management=False,pnl_activation=1000,pnl_profit_step=500,pnl_trail_step=500,max_trades=20,buffer=2,stop=80,target=80)
    variant=dict(settings=settings,trades=rows,incomplete_option_prices=0,warning='')
    payload={'variants':{'off':variant}} if dashboard=='index' else {'variants':[variant],'total':1}
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(headless=True);page=browser.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        def route(r):
            if 'site-data/' in r.request.url:r.fulfill(json=payload)
            elif 'logo' in r.request.url:r.fulfill(body='',content_type='image/png')
            else:r.fulfill(path=str(ROOT/('index.html' if dashboard=='index' else 'icecream.html')),content_type='text/html')
        page.route('https://weekday.test/**',route)
        page.goto('https://weekday.test/')
        if dashboard=='index':page.locator('#endDate').fill('2026-12-16')
        else:
            page.locator('#end').fill('2026-12-16')
            page.locator('#minuteExecution').uncheck()
        count='#trades' if dashboard=='index' else '#count'
        output='#body' if dashboard=='index' else '#output'
        page.locator('#run').click()
        page.wait_for_function(f"document.querySelector('{count}').textContent==='3'")
        grid=page.locator(output).inner_html()
        for checkbox in page.locator('input[name=weekday]').all():checkbox.uncheck()
        page.locator('input[name=weekday][value="5"]').check()
        assert page.locator(output).inner_html()==grid
        assert page.locator('input[name=weekday]').count()==5
        assert page.locator('input[name=weekday][value="0"]').count()==0
        assert page.locator('input[name=weekday][value="6"]').count()==0
        page.locator('#run').click()
        assert page.locator(count).inner_text()=='1'
        assert '650' in page.locator('#pnl').inner_text()
        assert page.locator('#accuracy').inner_text()=='100.00%'
        assert dates[0] in page.locator(output).inner_text()
        page.locator('input[name=weekday][value="5"]').uncheck()
        page.locator('#run').click()
        assert page.locator(count).inner_text()=='0'
        assert page.locator('#accuracy').inner_text()=='—'
        for day in ['1','2']:page.locator(f'input[name=weekday][value="{day}"]').check()
        page.locator('#run').click()
        assert page.locator(count).inner_text()=='2'
        assert '1,300' in page.locator('#pnl').inner_text()
        if dashboard=='index':
            with page.expect_download() as download:page.locator('#download').click()
            dest=tmp_path/'weekdays.csv';download.value.save_as(str(dest))
            with dest.open() as f:assert {r['entry_time'][:10] for r in csv.DictReader(f)}==set(dates[1:3])
            page.locator('[data-view=monthlyView]').click()
            assert page.locator('#monthlyAccuracy').inner_text()=='100.00%'
        else:
            page.locator('[data-view=months]').click()
            assert 'Accuracy' in page.locator('#output').inner_text()
            assert '100.00%' in page.locator('#output').inner_text()
            page.locator('input[name=weekday][value="5"]').check()
            page.locator('[data-view=compare]').click()
            page.wait_for_function("document.getElementById('output').textContent.includes('comparisons prepared')")
            # Pending Friday does not affect the already applied Monday/Tuesday comparison.
            cells=page.locator('#output tbody tr').first.locator('td')
            assert cells.nth(3).inner_text()=='2'
        formula="Array.from({length:210},(_,i)=>({option_points:i<83?'10':i<205?'-10':'0',lot_size:1,status:'Complete'}))"
        expression=('summarize('+formula+').accuracy') if dashboard=='index' else ('accuracy('+formula+')')
        assert page.evaluate(expression)=='39.52%'
        assert not errors
        browser.close()
