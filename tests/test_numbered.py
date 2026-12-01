from tests.support import WorkbenchCase


class NumberedCase(WorkbenchCase):
    def make_edition(self, text: str = '甲页\n乙页') -> dict:
        return self.approve_proof(self.proof(text=text))

    def open_sequence(self, edition: dict) -> dict:
        status, sequence = self.http.post(f'/editions/{edition["edition_id"]}/numbered', {})
        self.assertEqual(status, 201, sequence)
        return sequence

    def print_copy(self, edition: dict, body: tuple[str, ...], seal: tuple[str, ...]) -> dict:
        self.device.load_supply('default', body)
        self.device.load_supply('seal', seal)
        status, job = self.http.post('/jobs', {'edition_id': edition['edition_id'], 'numbered': True})
        self.assertEqual(status, 201, job)
        return job

    def make_two_copies(self) -> tuple[dict, dict, dict]:
        edition = self.make_edition()
        self.open_sequence(edition)
        first = self.print_copy(edition, ('A01', 'A02'), ('AS01',))
        second = self.print_copy(edition, ('B01', 'B02'), ('BS01',))
        return edition, first, second

    def receive(self, batch_id: int, sheet_id: str) -> None:
        status, result = self.http.post(f'/jobs/{batch_id}/sheets', {'sheet_id': sheet_id})
        self.assertEqual(status, 200, result)

    def gather(self, job: dict) -> None:
        for entry in job['manifest']:
            self.receive(job['batch_id'], entry['sheet_id'])
        self.receive(job['batch_id'], job['seal_sheet_id'])


class SequenceTests(NumberedCase):
    def test_open_and_reopen(self):
        edition = self.make_edition()
        sequence = self.open_sequence(edition)
        self.assertEqual(sequence['mode'], 'with_copy')
        self.assertEqual(sequence['copies'], [])
        self.assertEqual(sequence['edition_id'], edition['edition_id'])
        status, again = self.http.post(f'/editions/{edition["edition_id"]}/numbered', {})
        self.assertEqual(status, 200)
        self.assertEqual(again, sequence)
        self.assertEqual(self.http.get(f'/editions/{edition["edition_id"]}/numbered'), (200, sequence))
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM numbered_sequences'), 1)

    def test_sequence_not_found(self):
        edition = self.make_edition()
        self.assertEqual(self.http.get(f'/editions/{edition["edition_id"]}/numbered')[0], 404)
        self.assertEqual(self.http.get('/editions/999/numbered')[0], 404)
        status, html = self.http.page(f'/editions/{edition["edition_id"]}/numbered')
        self.assertEqual(status, 404)
        self.assertIn('找不到该编号序列', html)
        status, html = self.http.page(f'/editions/{edition["edition_id"]}')
        self.assertEqual(status, 200)
        self.assertIn('开办编号序列', html)
        status, html = self.http.form(f'/editions/{edition["edition_id"]}/numbered', {})
        self.assertEqual(status, 201)
        self.assertIn('编号序列已开办', html)
        status, html = self.http.page(f'/editions/{edition["edition_id"]}')
        self.assertIn('进入编号序列', html)
        self.assertIn('投印编号册', html)

    def test_print_requires_sequence(self):
        edition = self.make_edition()
        status, error = self.http.post('/jobs', {'edition_id': edition['edition_id'], 'numbered': True})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'sequence_not_open')
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM press_jobs'), 0)
        self.open_sequence(edition)
        job = self.print_copy(edition, ('A01', 'A02'), ('AS01',))
        self.assertEqual(job['formal_number'], 1)

    def test_copy_numbers_and_seal(self):
        edition, first, second = self.make_two_copies()
        self.assertEqual((first['formal_number'], second['formal_number']), (1, 2))
        self.assertEqual((first['seal_sheet_id'], second['seal_sheet_id']), ('AS01', 'BS01'))
        self.assertTrue(first['numbered'] and second['numbered'])
        self.assertEqual([entry['sheet_id'] for entry in first['manifest']], ['A01', 'A02'])
        self.assertEqual(self.http.get(f'/jobs/{first["batch_id"]}'), (200, first))
        tray = {sheet.sheet_id: sheet.text for sheet in self.device.read_tray()}
        self.assertEqual(tray['AS01'], f'正式件号 1\n原批号 {first["batch_id"]}')
        self.assertEqual(tray['BS01'], f'正式件号 2\n原批号 {second["batch_id"]}')
        status, sequence = self.http.get(f'/editions/{edition["edition_id"]}/numbered')
        self.assertEqual(status, 200)
        self.assertEqual([copy['formal_number'] for copy in sequence['copies']], [1, 2])
        self.assertEqual([copy['batch_id'] for copy in sequence['copies']],
                         [first['batch_id'], second['batch_id']])
        self.assertEqual(sequence['copies'][0]['seal'], {'sheet_id': 'AS01', 'received': False})
        self.assertEqual(sequence['copies'][0]['missing_pages'], [1, 2])
        self.assertEqual(sequence['copies'][0]['blocking'], ['missing_pages', 'seal_missing'])
        self.assertFalse(sequence['copies'][0]['ready'])

    def test_ordinary_print_on_numbered_edition(self):
        edition, first, _ = self.make_two_copies()
        self.device.load_supply('default', ('P01', 'P02'))
        ordinary = self.print_edition(edition)
        self.assertNotIn('numbered', ordinary)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM numbered_copies'), 2)
        status, receiving = self.http.get(f'/jobs/{ordinary["batch_id"]}/receiving')
        self.assertEqual(status, 200)
        self.assertNotIn('numbered', receiving)
        for entry in ordinary['manifest']:
            self.receive(ordinary['batch_id'], entry['sheet_id'])
        status, delivery = self.http.post(f'/jobs/{ordinary["batch_id"]}/deliver', {})
        self.assertEqual(status, 200)
        self.assertEqual(delivery['delivery_id'], 1)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM numbered_deliveries'), 0)

    def test_form_print_numbered(self):
        edition = self.make_edition()
        self.open_sequence(edition)
        self.device.load_supply('default', ('A01', 'A02'))
        self.device.load_supply('seal', ('AS01',))
        status, html = self.http.form('/jobs', {'edition_id': edition['edition_id'], 'numbered': '1'})
        self.assertEqual(status, 201)
        self.assertIn('编号册', html)
        self.assertIn('正式件号 1', html)
        self.assertEqual(self.scalar('SELECT formal_number FROM numbered_copies'), 1)


class NumberedReceivingTests(NumberedCase):
    def test_seal_receivable_before_body(self):
        _, first, _ = self.make_two_copies()
        batch = first['batch_id']
        status, result = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'AS01'})
        self.assertEqual(status, 200)
        self.assertEqual(result['kind'], 'seal')
        self.assertEqual(result['formal_number'], 1)
        self.assertIsNone(result['page_number'])
        self.assertEqual(result['missing_pages'], [1, 2])
        self.assertTrue(result['seal_received'])
        self.assertFalse(result['ready'])
        status, receiving = self.http.get(f'/jobs/{batch}/receiving')
        self.assertEqual(receiving['seal'], {'sheet_id': 'AS01', 'received': True})
        self.assertEqual(receiving['blocking'], ['missing_pages'])

    def test_receipt_replay(self):
        _, first, _ = self.make_two_copies()
        batch = first['batch_id']
        first_result = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'A01'})
        self.assertEqual(first_result[1]['missing_pages'], [2])
        self.assertEqual(self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'A01'}), first_result)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM numbered_receipts'), 1)

    def test_foreign_and_unknown_sheet(self):
        _, first, second = self.make_two_copies()
        batch = first['batch_id']
        status, error = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'B01'})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'foreign_sheet')
        status, error = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'BS01'})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'foreign_sheet')
        status, error = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'X99'})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'unknown_sheet')
        status, error = self.http.post(f'/jobs/{second["batch_id"]}/sheets', {'sheet_id': 'AS01'})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'foreign_sheet')
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM numbered_receipts'), 0)
        status, html = self.http.form(f'/jobs/{batch}/sheets', {'sheet_id': 'B02'})
        self.assertEqual(status, 409)
        self.assertIn('其他编号册', html)

    def test_ordinary_batch_rejects_numbered_paper(self):
        edition, first, _ = self.make_two_copies()
        self.device.load_supply('default', ('P01', 'P02'))
        ordinary = self.print_edition(edition)
        status, error = self.http.post(f'/jobs/{ordinary["batch_id"]}/sheets', {'sheet_id': 'A01'})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'wrong_batch_sheet')

    def test_unconfirmed_copy(self):
        edition = self.make_edition()
        self.open_sequence(edition)
        self.device.load_supply('default', ('A01', 'A02'))
        self.device.queue_scenario((1, -2), reply='lost', before_reply=1)
        status, job = self.http.post('/jobs', {'edition_id': edition['edition_id'], 'numbered': True})
        self.assertEqual(status, 201)
        self.assertEqual(job['status'], 'unconfirmed')
        self.assertEqual(job['formal_number'], 1)
        self.assertIsNone(job['seal_sheet_id'])
        batch = job['batch_id']
        status, receiving = self.http.get(f'/jobs/{batch}/receiving')
        self.assertEqual(status, 200)
        self.assertEqual(receiving['blocking'], ['unconfirmed_batch'])
        self.assertEqual(receiving['missing_pages'], [1, 2])
        status, error = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'A01'})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'unconfirmed_batch')
        status, error = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'unconfirmed_batch')

    def test_numbered_endpoints_on_ordinary_batch(self):
        edition = self.make_edition()
        self.open_sequence(edition)
        ordinary = self.print_edition(edition)
        batch = ordinary['batch_id']
        for action in ('seal', 'spoil', 'reprint'):
            with self.subTest(action=action):
                self.assertEqual(self.http.post(f'/jobs/{batch}/numbered/{action}',
                                                {'sheet_id': 'A01'})[0], 404)
        self.assertEqual(self.http.post('/jobs/999/numbered/spoil', {'sheet_id': 'A01'})[0], 404)

    def test_seal_print_failure(self):
        edition = self.make_edition()
        self.open_sequence(edition)
        self.device.load_supply('default', ('A01', 'A02'))
        status, job = self.http.post('/jobs', {'edition_id': edition['edition_id'], 'numbered': True})
        self.assertEqual(status, 201)
        self.assertEqual(job['status'], 'confirmed')
        self.assertIsNone(job['seal_sheet_id'])
        batch = job['batch_id']
        status, receiving = self.http.get(f'/jobs/{batch}/receiving')
        self.assertEqual(status, 200)
        self.assertIsNone(receiving['seal'])
        self.assertEqual(receiving['blocking'], ['missing_pages', 'seal_missing'])
        self.receive(batch, 'A01')
        self.receive(batch, 'A02')
        status, error = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'seal_missing')


class NumberedDeliveryTests(NumberedCase):
    def test_out_of_turn_delivery(self):
        edition, first, second = self.make_two_copies()
        self.gather(second)
        status, error = self.http.post(f'/jobs/{second["batch_id"]}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'out_of_turn')
        status, receiving = self.http.get(f'/jobs/{second["batch_id"]}/receiving')
        self.assertEqual(receiving['blocking'], ['out_of_turn'])
        self.assertFalse(receiving['ready'])
        self.gather(first)
        status, record = self.http.post(f'/jobs/{first["batch_id"]}/deliver', {})
        self.assertEqual(status, 200)
        self.assertEqual(record['formal_number'], 1)
        status, receiving = self.http.get(f'/jobs/{second["batch_id"]}/receiving')
        self.assertTrue(receiving['ready'])
        self.assertEqual(receiving['blocking'], [])
        status, record = self.http.post(f'/jobs/{second["batch_id"]}/deliver', {})
        self.assertEqual(status, 200)
        self.assertEqual(record['formal_number'], 2)

    def test_missing_pages_and_seal(self):
        _, first, _ = self.make_two_copies()
        batch = first['batch_id']
        self.receive(batch, 'A01')
        status, error = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'missing_pages')
        self.assertEqual(error['missing_pages'], [2])
        self.receive(batch, 'A02')
        status, error = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'seal_missing')
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM numbered_deliveries'), 0)

    def test_delivery_record_and_lookup(self):
        edition, first, second = self.make_two_copies()
        self.gather(first)
        self.gather(second)
        for job, number, seal, sheets in ((first, 1, 'AS01', ['A01', 'A02']),
                                          (second, 2, 'BS01', ['B01', 'B02'])):
            status, record = self.http.post(f'/jobs/{job["batch_id"]}/deliver', {})
            self.assertEqual(status, 200)
            self.assertEqual(record['formal_number'], number)
            self.assertEqual(record['edition_id'], edition['edition_id'])
            self.assertEqual(record['batch_id'], job['batch_id'])
            self.assertEqual(record['seal_sheet_id'], seal)
            self.assertEqual([page['sheet_id'] for page in record['pages']], sheets)
            self.assertEqual([page['page_number'] for page in record['pages']], [1, 2])
            self.assertEqual({page['device_task_id'] for page in record['pages']},
                             {job['device_task_id']})
            self.assertEqual(self.http.post(f'/jobs/{job["batch_id"]}/deliver', {}), (200, record))
            self.assertEqual(
                self.http.get(f'/editions/{edition["edition_id"]}/numbered/{number}'),
                (200, record))
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM numbered_deliveries'), 2)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM deliveries'), 0)
        status, receiving = self.http.get(f'/jobs/{first["batch_id"]}/receiving')
        self.assertEqual(receiving['blocking'], ['delivered'])
        self.assertEqual(receiving['delivery']['formal_number'], 1)
        self.assertEqual(self.http.get(f'/editions/{edition["edition_id"]}/numbered/3')[0], 404)
        status, html = self.http.page(f'/editions/{edition["edition_id"]}/numbered/1')
        self.assertEqual(status, 200)
        self.assertIn('正式件号 1', html)
        self.assertIn('AS01', html)

    def test_restart_keeps_records(self):
        edition, first, second = self.make_two_copies()
        self.gather(first)
        for entry in second['manifest']:
            self.receive(second['batch_id'], entry['sheet_id'])
        status, record = self.http.post(f'/jobs/{first["batch_id"]}/deliver', {})
        self.assertEqual(status, 200)
        self.restart()
        path = f'/editions/{edition["edition_id"]}/numbered'
        self.assertEqual(self.http.get(f'{path}/1'), (200, record))
        self.assertEqual(self.http.post(f'/jobs/{first["batch_id"]}/deliver', {}), (200, record))
        status, sequence = self.http.get(path)
        self.assertEqual(status, 200)
        self.assertEqual([copy['formal_number'] for copy in sequence['copies']], [1, 2])
        self.assertTrue(sequence['copies'][0]['delivered'])
        self.assertFalse(sequence['copies'][1]['delivered'])
        self.assertEqual(sequence['copies'][1]['missing_pages'], [])
        status, error = self.http.post(f'/jobs/{second["batch_id"]}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'seal_missing')

    def test_seal_endpoint_not_used(self):
        _, first, _ = self.make_two_copies()
        status, error = self.http.post(f'/jobs/{first["batch_id"]}/numbered/seal', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'seal_with_copy')
        status, html = self.http.form(f'/jobs/{first["batch_id"]}/numbered/seal', {})
        self.assertEqual(status, 409)
        self.assertIn('随册出签', html)


class SpoilReprintTests(NumberedCase):
    def test_spoil_and_reprint_body(self):
        edition, first, _ = self.make_two_copies()
        batch = first['batch_id']
        self.gather(first)
        status, result = self.http.post(f'/jobs/{batch}/numbered/spoil', {'sheet_id': 'A02'})
        self.assertEqual(status, 200)
        self.assertEqual(result['pending_replacements'], ['A02'])
        status, receiving = self.http.get(f'/jobs/{batch}/receiving')
        self.assertEqual(receiving['missing_pages'], [2])
        self.assertEqual(receiving['pending_replacements'], ['A02'])
        self.assertEqual(receiving['blocking'], ['missing_pages'])
        status, error = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'A02'})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'spoiled_sheet')
        status, error = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['missing_pages'], [2])
        self.device.load_supply('default', ('A03',))
        status, result = self.http.post(f'/jobs/{batch}/numbered/reprint', {'sheet_id': 'A02'})
        self.assertEqual(status, 200)
        self.assertEqual(result['sheet_id'], 'A03')
        self.assertEqual(result['replaces'], 'A02')
        self.assertEqual(result['page_number'], 2)
        self.assertEqual(self.device.read_tray()[-1].text, '乙页')
        status, error = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'A02'})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'spoiled_sheet')
        status, error = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['missing_pages'], [2])
        self.receive(batch, 'A03')
        status, record = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 200)
        self.assertEqual([page['sheet_id'] for page in record['pages']], ['A01', 'A03'])
        self.assertEqual(self.http.get(f'/editions/{edition["edition_id"]}/numbered/1'), (200, record))

    def test_spoil_and_reprint_seal(self):
        edition, first, second = self.make_two_copies()
        batch = first['batch_id']
        self.gather(first)
        status, _ = self.http.post(f'/jobs/{batch}/numbered/spoil', {'sheet_id': 'AS01'})
        self.assertEqual(status, 200)
        status, receiving = self.http.get(f'/jobs/{batch}/receiving')
        self.assertIsNone(receiving['seal'])
        self.assertEqual(receiving['pending_replacements'], ['AS01'])
        self.assertEqual(receiving['blocking'], ['seal_missing'])
        status, error = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'AS01'})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'spoiled_sheet')
        status, error = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'seal_missing')
        self.device.load_supply('seal', ('AS02',))
        status, result = self.http.post(f'/jobs/{batch}/numbered/reprint', {'sheet_id': 'AS01'})
        self.assertEqual(status, 200)
        self.assertEqual(result['sheet_id'], 'AS02')
        self.assertEqual(result['kind'], 'seal')
        self.assertEqual(result['formal_number'], 1)
        tray = {sheet.sheet_id: sheet.text for sheet in self.device.read_tray()}
        self.assertEqual(tray['AS02'], f'正式件号 1\n原批号 {batch}')
        status, receiving = self.http.get(f'/jobs/{batch}/receiving')
        self.assertEqual(receiving['seal'], {'sheet_id': 'AS02', 'received': False})
        self.receive(batch, 'AS02')
        status, record = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 200)
        self.assertEqual(record['seal_sheet_id'], 'AS02')
        self.gather(second)
        self.assertEqual(self.http.post(f'/jobs/{second["batch_id"]}/deliver', {})[1]['formal_number'], 2)

    def test_spoil_unreceived_sheet(self):
        _, first, _ = self.make_two_copies()
        batch = first['batch_id']
        status, result = self.http.post(f'/jobs/{batch}/numbered/spoil', {'sheet_id': 'A01'})
        self.assertEqual(status, 200)
        self.device.load_supply('default', ('A03',))
        status, result = self.http.post(f'/jobs/{batch}/numbered/reprint', {'sheet_id': 'A01'})
        self.assertEqual(result['sheet_id'], 'A03')
        self.receive(batch, 'A03')
        self.receive(batch, 'A02')
        self.receive(batch, 'AS01')
        status, record = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 200)
        self.assertEqual([page['sheet_id'] for page in record['pages']], ['A03', 'A02'])

    def test_spoil_reprint_validation(self):
        _, first, second = self.make_two_copies()
        batch = first['batch_id']
        for sheet_id, code in (('X99', 'unknown_sheet'), ('B01', 'foreign_sheet')):
            with self.subTest(sheet_id=sheet_id):
                status, error = self.http.post(f'/jobs/{batch}/numbered/spoil', {'sheet_id': sheet_id})
                self.assertEqual((status, error['error']), (409, code))
        status, error = self.http.post(f'/jobs/{batch}/numbered/reprint', {'sheet_id': 'A01'})
        self.assertEqual((status, error['error']), (409, 'not_spoiled'))
        self.http.post(f'/jobs/{batch}/numbered/spoil', {'sheet_id': 'A01'})
        status, error = self.http.post(f'/jobs/{batch}/numbered/spoil', {'sheet_id': 'A01'})
        self.assertEqual((status, error['error']), (409, 'spoiled_sheet'))
        self.device.load_supply('default', ('A03',))
        self.assertEqual(self.http.post(f'/jobs/{batch}/numbered/reprint',
                                        {'sheet_id': 'A01'})[1]['sheet_id'], 'A03')
        status, error = self.http.post(f'/jobs/{batch}/numbered/reprint', {'sheet_id': 'A01'})
        self.assertEqual((status, error['error']), (409, 'already_replaced'))
        status, error = self.http.post(f'/jobs/{batch}/numbered/spoil', {'sheet_id': 'A01'})
        self.assertEqual((status, error['error']), (409, 'spoiled_sheet'))
        status, error = self.http.post(f'/jobs/{second["batch_id"]}/numbered/reprint',
                                       {'sheet_id': 'A02'})
        self.assertEqual((status, error['error']), (409, 'foreign_sheet'))

    def test_delivery_closes_exchange(self):
        _, first, _ = self.make_two_copies()
        batch = first['batch_id']
        self.gather(first)
        self.http.post(f'/jobs/{batch}/numbered/spoil', {'sheet_id': 'A02'})
        self.device.load_supply('default', ('A03',))
        self.http.post(f'/jobs/{batch}/numbered/reprint', {'sheet_id': 'A02'})
        self.receive(batch, 'A03')
        status, record = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 200)
        for action, payload in (('spoil', {'sheet_id': 'A03'}), ('reprint', {'sheet_id': 'A02'}),
                                ('spoil', {'sheet_id': 'AS01'})):
            with self.subTest(action=(action, payload)):
                status, error = self.http.post(f'/jobs/{batch}/numbered/{action}', payload)
                self.assertEqual(status, 409)
                self.assertEqual(error['error'], 'delivery_closed')
        self.assertEqual(self.http.post(f'/jobs/{batch}/deliver', {}), (200, record))


class NumberedPageTests(NumberedCase):
    def test_receiving_page_html(self):
        _, first, _ = self.make_two_copies()
        batch = first['batch_id']
        self.receive(batch, 'A01')
        self.receive(batch, 'AS01')
        status, html = self.http.page(f'/jobs/{batch}/receiving')
        self.assertEqual(status, 200)
        self.assertIn('正式件号 1', html)
        self.assertIn('在用封签：AS01（已点收）', html)
        self.assertIn('欠页：2', html)
        self.assertIn('挡办原因：正文欠页', html)
        self.assertIn('报废与重出', html)
        self.http.post(f'/jobs/{batch}/numbered/spoil', {'sheet_id': 'A02'})
        status, html = self.http.page(f'/jobs/{batch}/receiving')
        self.assertIn('待换件', html)
        self.assertIn('A02', html)

    def test_sequence_page_html(self):
        edition, first, second = self.make_two_copies()
        self.gather(first)
        self.http.post(f'/jobs/{first["batch_id"]}/deliver', {})
        status, html = self.http.page(f'/editions/{edition["edition_id"]}/numbered')
        self.assertEqual(status, 200)
        self.assertIn('随册出签', html)
        self.assertIn('已交出', html)
        self.assertIn('按正式号查阅', html)
        self.assertIn('投印下一编号册', html)
        self.assertIn(f'/jobs/{second["batch_id"]}/receiving', html)
