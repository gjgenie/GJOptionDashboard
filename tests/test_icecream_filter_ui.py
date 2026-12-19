from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('minute',[False,True])
def test_pivot_premium_controls_submit_matching_results_and_csv(tmp_path,minute):
    playwright=pytest.importorskip('playwright.sync_api')
    base=dict(start_date='2026-01-01',end_date='2026-12-11',max_trades=20,buffer=2,stop=80,target=80,option_position='buy',minute_execution=minute)
    row=dict(entry_time='2026-12-04 10:05:00',exit_time='2026-12-04 11:00:00',direction='BUY',option_points='10',lot_size=65,status='Complete',entry_strike='25000',expiry='2026-12-08',option_type='CE',option_position='buy')
    off=dict(settings=base,trades=[row,row],incomplete_option_prices=0,warning='')
    pivot=dict(settings={**base,'pivot_filter':True},trades=[{**row,'pivot_source_date':'2026-12-03','pivot_r1':24900,'pivot_s1':24700,'pivot_p':24800}],incomplete_option_prices=0,warning='')
    premium=dict(settings={**pivot['settings'],'pnl_trail':True,'pnl_activation':2000,'pnl_profit_step':500,'pnl_trail_step':500},trades=[{**pivot['trades'][0],'option_points':'20','pnl_locked':'500'}],incomplete_option_prices=0,warning='')
    with playwright.sync_playwright() as p:
        browser=p.chromium.launch(headless=True);page=browser.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        def route(r):
            if 'site-data/' in r.request.url:r.fulfill(json={'variants':[off,pivot,premium],'total':3})
            else:r.fulfill(body=(ROOT/'icecream/index.html').read_text().replace('const publishedMode=false;','const publishedMode=true;'),content_type='text/html')
        page.route('https://ice.test/**',route);page.goto('https://ice.test/')
        assert page.locator('#count').inner_text()=='—'
        assert page.locator('#minuteExecution').is_checked()
        if not minute:page.locator('#minuteExecution').uncheck()
        assert page.locator('#pnlActivation').is_disabled()
        page.locator('#run').click();page.wait_for_function("document.getElementById('count').textContent==='2'")
        old=page.locator('#output').inner_html();page.locator('#pivotFilter').check()
        assert page.locator('#output').inner_html()==old
        page.locator('#run').click();assert page.locator('#count').inner_text()=='1'
        page.locator('.detail-toggle').first.click();assert 'R1' in page.locator('.detail-row').inner_text()
        page.locator('#pnlTrail').check();page.locator('#pnlPreset').select_option('2000/500/500')
        assert page.locator('#pnlActivation').input_value()=='2000'
        assert '650' in page.locator('#pnl').inner_text()
        page.locator('#run').click();assert '1,300' in page.locator('#pnl').inner_text()
        with page.expect_download() as download:page.locator('#download').click()
        path=tmp_path/'trades.csv';download.value.save_as(str(path))
        assert 'pivot_r1' in path.read_text() and '2000' in path.read_text()
        page.locator('#pnlPreset').select_option('500/500/500');page.locator('#run').click()
        assert page.locator('#count').inner_text()=='—'
        assert page.locator('#download').is_disabled()
        assert 'not in the published' in page.locator('#status').inner_text()
        assert not errors
        page.set_viewport_size({'width':390,'height':844});page.screenshot(path='/tmp/gj-icecream-new-controls.png',full_page=True)
        browser.close()
