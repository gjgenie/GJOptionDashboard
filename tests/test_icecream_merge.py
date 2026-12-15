import copy
import pytest
from icecream.merge_comparisons import combine


def dataset(start,end):
    row={'entry_time':start+' 10:00:00','status':'Complete'}
    settings={'start_date':start,'end_date':end,'stop':80,'target':80,'option_position':'buy','max_trades':20,'buffer':2}
    v={'settings':settings,'trades':[row],'warning':'','additional_opstra_requests':0}
    return {'version':7,'mode':'saved','total':32,'completed':32,'variants':[copy.deepcopy(v) for _ in range(32)]}


def test_merge_periods_preserves_chronology_and_settings():
    a=dataset('2026-07-01','2026-09-30');b=dataset('2026-10-01','2026-12-11')
    result=combine(a,b);v=result['variants'][0]
    assert v['settings']['start_date']=='2026-07-01' and v['settings']['end_date']=='2026-12-11'
    assert [r['entry_time'][:10] for r in v['trades']]==['2026-07-01','2026-10-01']


def test_merge_rejects_mismatched_scenarios():
    a=dataset('2026-07-01','2026-09-30');b=dataset('2026-10-01','2026-12-11')
    b['variants'][0]['settings']['target']=40
    with pytest.raises(ValueError,match='settings'):combine(a,b)


def test_requested_scenarios_cover_both_positions_and_all_limits():
    from icecream.prepare import jobs_for
    jobs=jobs_for('2026-01-01','2026-12-11')
    assert len(jobs)==32
    assert {(j['stop'],j['target']) for j in jobs}=={(80,80),(80,40),(40,40),(20,40)}
    assert {j['max_trades'] for j in jobs}=={2,4,10,20}
    assert {j['option_position'] for j in jobs}=={'buy','sell'}
    assert len({(j['option_position'],j['max_trades'],j['stop'],j['target']) for j in jobs})==32
