import json
import re
import tempfile
from pathlib import Path

from press.device import DeviceRig
from tests.support import Loopback


def _linked_id(body: str, collection: str) -> int:
    match = re.search(rf'href="/{collection}/([0-9]+)"', body)
    assert match is not None, f'页面缺少 {collection} 原号链接'
    return int(match.group(1))


def _layout(pages: list[dict]) -> list[dict]:
    return [{'page': page['page_number'], 'text': page['text'],
             'sources': [[line['section_id'], line['source_line']] for line in page['lines']]}
            for page in pages]


def main() -> None:
    sample = json.loads(Path(__file__).with_name('gallery.json').read_text(encoding='utf-8'))
    draft = sample['draft']
    draft_path = f'/drafts/{draft["draft_id"]}'
    expected = [
        {'page': 1, 'text': '甲𠀋乙\n🙂丙丁', 'sources': [['s1', 1], ['s1', 1]]},
        {'page': 2, 'text': '戊\n辛壬', 'sources': [['s1', 1], ['s2', 2]]},
    ]
    downstream_expected = {
        'printed': [['P10', '甲𠀋乙\n🙂丙丁'], ['P20', '戊\n辛壬']],
        'sheet_by_page': [[1, 'P10'], [2, 'P20']],
        'missing_after_first': [2], 'early_delivery_status': 409,
        'delivered': [
            {'page': 1, 'text': '甲𠀋乙\n🙂丙丁', 'sources': [['s1', 1], ['s1', 1]]},
            {'page': 2, 'text': '戊\n辛壬', 'sources': [['s1', 1], ['s2', 2]]},
        ],
        'same_snapshot_after_restart': True,
    }
    rig = DeviceRig(serial_prefix='GALLERY')
    rig.load_supply('default', tuple(sample['stock']))
    rig.queue_scenario(tuple(sample['events']), manifest='reverse')
    with tempfile.TemporaryDirectory(prefix='printroom-demo-') as folder:
        database = Path(folder) / 'printroom.sqlite3'
        with Loopback(database, rig) as http:
            status, html = http.form('/drafts', draft)
            assert status == 200 and '查看当前校样并复核' in html, html
            status, html = http.page(draft_path + '/review')
            assert status == 200, html
            seen = re.search(r'name="proof_id" value="([0-9a-f]+)"', html)
            assert seen is not None, html
            status, proof = http.get(draft_path + '/proof')
            assert status == 200 and seen[1] == proof['proof_id'], proof
            actual = _layout(proof['pages'])
            assert actual == expected, actual
            status, html = http.form(draft_path + '/approve', {'proof_id': seen[1]})
            assert status == 201, html
            edition_id = _linked_id(html, 'editions')
            status, html = http.form('/jobs', {'edition_id': edition_id})
            assert status == 201 and '已确认' in html, html
            batch = _linked_id(html, 'jobs')
            job_path = f'/jobs/{batch}'
            status, job = http.get(job_path)
            assert status == 200 and job['edition_id'] == edition_id, job
            printed = [[sheet.sheet_id, sheet.text] for sheet in rig.read_tray()]
            assert printed == downstream_expected['printed'], printed
            status, html = http.form(job_path + '/sheets', {'sheet_id': printed[0][0]})
            assert status == 200 and '欠页：2' in html, html
            status, current = http.get(job_path + '/receiving')
            assert status == 200 and current['delivery_id'] is None, current
            denied, error = http.form(job_path + '/deliver', {})
            assert denied == 409 and '提交时欠页：2' in error, error
            status, html = http.form(job_path + '/sheets', {'sheet_id': printed[1][0]})
            assert status == 200 and '所有页面已点齐，可以交件' in html, html
            status, html = http.form(job_path + '/deliver', {})
            assert status == 200, html
            delivery_id = _linked_id(html, 'deliveries')
            status, before = http.get(f'/deliveries/{delivery_id}')
            assert status == 200 and before['batch_id'] == batch, before
            revised = {**draft, 'manuscript': sample['revised_manuscript']}
            assert http.form('/drafts', revised)[0] == 200
        with Loopback(database, DeviceRig(serial_prefix='REOPEN')) as http:
            status, after = http.get(f'/deliveries/{delivery_id}')
            assert status == 200, after
            assert http.post(job_path + '/deliver', {}) == (200, before)
            assert http.get(draft_path + '/proof')[1]['revision'] == 2
    downstream_actual = {
        'printed': printed,
        'sheet_by_page': [[page['page_number'], page['sheet_id']] for page in after['pages']],
        'missing_after_first': current['missing_pages'], 'early_delivery_status': denied,
        'delivered': _layout(after['pages']),
        'same_snapshot_after_restart': before == after,
    }
    assert downstream_actual == downstream_expected, downstream_actual
    assert after['edition_id'] == edition_id
    assert {page['device_task_id'] for page in after['pages']} == {job['device_task_id']}
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'v1', 'input': sample, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': ['layout/manuscript.py', 'layout/linewrap.py', 'layout/pagination.py', 'edition/review.py',
                       'press/dispatch.py', 'press/receipts.py', 'receiving/sheets.py', 'receiving/delivery.py'],
        'oracle': '将七码点逐个计数切成三、三、一，乙栏正文在第二源行并占第二页最后一行。按样例纸包中原纸顺序逐页核对台架及交件结果。',
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
