"""编号交件演示：开办序列、随册出签、点收、报废重出、按号交件、按正式号查回实交纸。

从 samples/numbered.json 读取同一份两页正文及两册的具名供纸，通过环回 HTTP 办理，
使用独立临时库；断言失败时退出码非零。
"""
import json
import tempfile
from pathlib import Path

from press.device import DeviceRig
from tests.support import Loopback


def main() -> None:
    sample = json.loads(Path(__file__).with_name('numbered.json').read_text(encoding='utf-8'))
    draft = sample['draft']
    copies = {copy['label']: copy for copy in sample['copies']}
    rig = DeviceRig(serial_prefix='NUMBERED')
    actual = {}
    with tempfile.TemporaryDirectory(prefix='printroom-numbered-') as folder:
        database = Path(folder) / 'printroom.sqlite3'
        with Loopback(database, rig) as http:
            status, proof = http.post('/drafts', draft)
            assert status == 200, proof
            status, edition = http.post(f'/drafts/{draft["draft_id"]}/approve',
                                        {'proof_id': proof['proof_id']})
            assert status == 201, edition
            edition_id = edition['edition_id']

            # 开办编号序列；重复开办仍是同一条。
            status, sequence = http.post(f'/editions/{edition_id}/numbered', {})
            assert status == 201 and sequence['mode'] == 'with_copy' and sequence['copies'] == [], sequence
            status, again = http.post(f'/editions/{edition_id}/numbered', {})
            assert status == 200 and again == sequence, again

            # 先办 A 再办 B，随册出签：首签随编号册投印。
            batches = {}
            for label in ('A', 'B'):
                copy = copies[label]
                rig.load_supply('default', tuple(copy['body_stock']))
                rig.load_supply('seal', (copy['seal_stock'][0],))
                status, job = http.post('/jobs', {'edition_id': edition_id, 'numbered': True})
                assert status == 201 and job['numbered'] is True, job
                batches[label] = job
            assert batches['A']['formal_number'] == 1 and batches['A']['seal_sheet_id'] == 'AS01'
            assert batches['B']['formal_number'] == 2 and batches['B']['seal_sheet_id'] == 'BS01'
            batch_a, batch_b = batches['A']['batch_id'], batches['B']['batch_id']

            # A 首轮只点 A01；B 点齐正文并点收首签。
            status, receipt = http.post(f'/jobs/{batch_a}/sheets', {'sheet_id': 'A01'})
            assert status == 200 and receipt['missing_pages'] == [2], receipt
            for sheet_id in ('B01', 'B02', 'BS01'):
                status, receipt = http.post(f'/jobs/{batch_b}/sheets', {'sheet_id': sheet_id})
                assert status == 200, receipt
            assert receipt['ready'] is False  # 点齐但未轮到，仍不可交。

            # B 即使点齐也须等 A 交出：越号交件 409。
            status, error = http.post(f'/jobs/{batch_b}/deliver', {})
            assert status == 409 and error['error'] == 'out_of_turn', error
            actual['out_of_turn'] = error['error']

            # 正文未点齐时也可点收封签；随后 A 点齐。
            status, receipt = http.post(f'/jobs/{batch_a}/sheets', {'sheet_id': 'AS01'})
            assert status == 200 and receipt['kind'] == 'seal' and receipt['missing_pages'] == [2], receipt
            status, html = http.form(f'/jobs/{batch_a}/sheets', {'sheet_id': 'A02'})
            assert status == 200 and '对应第 2 页' in html, html

            # 报废第 2 页和首签封签。
            status, spoiled = http.post(f'/jobs/{batch_a}/numbered/spoil', {'sheet_id': 'A02'})
            assert status == 200 and spoiled['pending_replacements'] == ['A02'], spoiled
            status, spoiled = http.post(f'/jobs/{batch_a}/numbered/spoil', {'sheet_id': 'AS01'})
            assert status == 200 and spoiled['pending_replacements'] == ['A02', 'AS01'], spoiled

            # 交前查看欠页和缺签；待换件在列。
            status, receiving = http.get(f'/jobs/{batch_a}/receiving')
            assert status == 200, receiving
            assert receiving['missing_pages'] == [2] and receiving['seal'] is None, receiving
            assert receiving['pending_replacements'] == ['A02', 'AS01'], receiving
            assert receiving['blocking'] == ['missing_pages', 'seal_missing'], receiving
            status, html = http.page(f'/jobs/{batch_a}/receiving')
            assert status == 200 and '待换件' in html and '挡办原因' in html, html

            # 点回作废原纸、串册纸均 409。
            status, error = http.post(f'/jobs/{batch_a}/sheets', {'sheet_id': 'A02'})
            assert status == 409 and error['error'] == 'spoiled_sheet', error
            status, error = http.post(f'/jobs/{batch_a}/sheets', {'sheet_id': 'B01'})
            assert status == 409 and error['error'] == 'foreign_sheet', error
            actual['spoiled_and_foreign'] = [409, 409]

            # 欠页缺签时交件 409。
            status, error = http.post(f'/jobs/{batch_a}/deliver', {})
            assert status == 409 and error['missing_pages'] == [2], error

            # 用清单中的替纸重出：封签沿用原正式号和原批号，正文沿用原批原页。
            rig.load_supply('default', tuple(copies['A']['replacement_stock']))
            rig.load_supply('seal', (copies['A']['seal_stock'][1],))
            status, reprint = http.post(f'/jobs/{batch_a}/numbered/reprint', {'sheet_id': 'A02'})
            assert status == 200 and reprint['sheet_id'] == 'A03' and reprint['replaces'] == 'A02', reprint
            status, reprint = http.post(f'/jobs/{batch_a}/numbered/reprint', {'sheet_id': 'AS01'})
            assert status == 200 and reprint['sheet_id'] == 'AS02' and reprint['formal_number'] == 1, reprint

            # 替纸重新点收后，先后交出 1、2 号。
            for sheet_id in ('A03', 'AS02'):
                status, receipt = http.post(f'/jobs/{batch_a}/sheets', {'sheet_id': sheet_id})
                assert status == 200, receipt
            assert receipt['ready'] is True
            status, record_a = http.post(f'/jobs/{batch_a}/deliver', {})
            assert status == 200, record_a
            status, html = http.form(f'/jobs/{batch_b}/deliver', {})
            assert status == 200 and '正式件号 2' in html, html
            status, record_b = http.get(f'/editions/{edition_id}/numbered/2')
            assert status == 200, record_b

            # 按正式号查回实交纸：首册的封签与第 2 页均为换后的纸。
            status, looked_up = http.get(f'/editions/{edition_id}/numbered/1')
            assert status == 200 and looked_up == record_a, looked_up
            assert record_a['seal_sheet_id'] == 'AS02', record_a
            assert [page['sheet_id'] for page in record_a['pages']] == ['A01', 'A03'], record_a
            assert record_b['seal_sheet_id'] == 'BS01', record_b
            assert [page['sheet_id'] for page in record_b['pages']] == ['B01', 'B02'], record_b

            # 已交册重投复领原件，且不能换纸。
            assert http.post(f'/jobs/{batch_a}/deliver', {}) == (200, record_a)
            status, error = http.post(f'/jobs/{batch_a}/numbered/spoil', {'sheet_id': 'A03'})
            assert status == 409 and error['error'] == 'delivery_closed', error
            actual['delivery_closed'] = error['error']

            # 普通批和旧交件照常：同一印样仍可投普通批，普通交件号独立。
            rig.load_supply('default', ('P01', 'P02'))
            status, ordinary = http.post('/jobs', {'edition_id': edition_id})
            assert status == 201 and 'numbered' not in ordinary, ordinary
            assert ordinary['status'] == 'confirmed', ordinary
            ordinary_batch = ordinary['batch_id']
            for entry in ordinary['manifest']:
                http.post(f'/jobs/{ordinary_batch}/sheets', {'sheet_id': entry['sheet_id']})
            status, ordinary_delivery = http.post(f'/jobs/{ordinary_batch}/deliver', {})
            assert status == 200 and ordinary_delivery['delivery_id'] == 1, ordinary_delivery
            actual['ordinary_delivery_id'] = ordinary_delivery['delivery_id']

            # 序列页展示可交册、挡办原因和待换件。
            status, sequence = http.get(f'/editions/{edition_id}/numbered')
            assert status == 200, sequence
            assert [copy['delivered'] for copy in sequence['copies']] == [True, True], sequence

            # 台架出纸盘可按实纸号读到封签纸面：正式件号和原批号带标签。
            tray = {sheet.sheet_id: sheet.text for sheet in rig.read_tray()}
            assert tray['AS02'] == f'正式件号 1\n原批号 {batch_a}', tray['AS02']
            assert tray['BS01'] == f'正式件号 2\n原批号 {batch_b}', tray['BS01']
            actual['seal_faces'] = {'AS02': tray['AS02'], 'BS01': tray['BS01']}
            actual['records'] = {'1': record_a, '2': record_b}

        # 重开服务后可用原号核对记录，并从同一批重领。
        with Loopback(database, DeviceRig(serial_prefix='REOPEN')) as http:
            status, after = http.get(f'/editions/{edition_id}/numbered/1')
            assert status == 200 and after == record_a, after
            assert http.post(f'/jobs/{batch_a}/deliver', {}) == (200, record_a)
            assert http.get(f'/editions/{edition_id}/numbered/2') == (200, record_b)
            status, sequence = http.get(f'/editions/{edition_id}/numbered')
            assert status == 200 and [copy['formal_number'] for copy in sequence['copies']] == [1, 2]
            assert http.get(f'/deliveries/{ordinary_delivery["delivery_id"]}') == (200, ordinary_delivery)
            actual['same_records_after_restart'] = True

    expected_records = {'1': {'seal_sheet_id': 'AS02', 'pages': ['A01', 'A03']},
                        '2': {'seal_sheet_id': 'BS01', 'pages': ['B01', 'B02']}}
    actual_records = {number: {'seal_sheet_id': record['seal_sheet_id'],
                               'pages': [page['sheet_id'] for page in record['pages']]}
                      for number, record in actual['records'].items()}
    assert actual_records == expected_records, actual_records
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': 'numbered-v1', 'mode': 'with_copy', 'input': sample,
        'expected': expected_records, 'actual': actual_records,
        'downstream': {key: actual[key] for key in
                       ('out_of_turn', 'spoiled_and_foreign', 'delivery_closed',
                        'ordinary_delivery_id', 'seal_faces', 'same_records_after_restart')},
        'code_paths': ['numbered/store.py', 'numbered/copies.py', 'workbench/numbered_pages.py',
                       'workbench/press_pages.py', 'workbench/receiving_pages.py'],
        'oracle': '随册出签：首签随册投印，B 点齐也须等 A 交出；报废第 2 页与封签后按原号重出 '
                  'A03、AS02 并重新点收，依次交出 1、2 号；按正式号查回首册实交纸为 AS02 与 A01、A03。',
    }, ensure_ascii=False))


if __name__ == '__main__':
    main()
