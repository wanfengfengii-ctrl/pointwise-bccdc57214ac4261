from tests.support import WorkbenchCase


class DeliveryTests(WorkbenchCase):
    def test_wrong_batch_sheet(self):
        first = self.make_job('甲页\n观察')
        second = self.make_job('乙页\n提问')
        batch = first['batch_id']
        foreign = second['manifest'][0]['sheet_id']
        status, error = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': foreign})
        self.assertEqual(status, 409)
        self.assertEqual(error['error'], 'wrong_batch_sheet')
        self.assertEqual(error['receiving']['received'], [])
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM received_sheets'), 0)
        self.assertEqual(self.http.get(f'/jobs/{batch}/receiving')[1]['missing_pages'], [1, 2])

    def test_identical_foreign(self):
        first = self.make_job('同文\n同文')
        second = self.make_job('另文\n同文')
        foreign = second['manifest'][1]['sheet_id']
        physical = {sheet.sheet_id: sheet.text for sheet in self.device.read_tray()}
        self.assertEqual(physical[first['manifest'][0]['sheet_id']], physical[foreign])
        status, html = self.http.form(f'/jobs/{first["batch_id"]}/sheets', {'sheet_id': foreign})
        self.assertEqual(status, 409)
        self.assertIn('原纸号不在该批清单中', html)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM received_sheets'), 0)
        status, result = self.http.post(f'/jobs/{second["batch_id"]}/sheets', {'sheet_id': foreign})
        self.assertEqual(status, 200)
        self.assertEqual(result['page_number'], 2)
        self.assertEqual(result['missing_pages'], [1])

    def test_unconfirmed_batch(self):
        self.device.load_supply('default', ('A01', 'A02'))
        self.device.queue_scenario((1, -2), reply='lost', before_reply=1)
        job = self.make_job('同文\n同文')
        paper, = self.device.read_tray()
        self.assertEqual(paper.sheet_id, 'A01')
        batch = job['batch_id']
        status, result = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': paper.sheet_id})
        self.assertEqual(status, 409)
        self.assertEqual(result['error'], 'unconfirmed_batch')
        self.assertEqual(result['receiving']['missing_pages'], [1, 2])
        self.assertEqual(result['receiving']['received'], [])
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM received_sheets'), 0)

    def test_partial_then_complete(self):
        self.device.load_supply('default', ('P10', 'P20'))
        job = self.make_job('导览\n\n提示')
        batch = job['batch_id']
        receiving = f'/jobs/{batch}'
        for _ in range(2):
            status, html = self.http.form(receiving + '/sheets', {'sheet_id': 'P10'})
            self.assertEqual(status, 200)
            self.assertIn('欠页：2', html)
            self.assertIn('对应第 1 页', html)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM received_sheets'), 1)
        status, html = self.http.form(receiving + '/deliver', {})
        self.assertEqual(status, 409)
        self.assertIn('提交时欠页：2', html)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM deliveries'), 0)
        status, html = self.http.form(receiving + '/sheets', {'sheet_id': 'P20'})
        self.assertEqual(status, 200)
        self.assertIn('所有页面已点齐，可以交件', html)
        self.assertIn('办理交件', html)
        self.assertEqual(self.http.form(receiving + '/deliver', {})[0], 200)
        delivery_id = self.http.get(receiving + '/receiving')[1]['delivery_id']
        status, delivery = self.http.get(f'/deliveries/{delivery_id}')
        self.assertEqual(status, 200)
        self.assertEqual(delivery['batch_id'], batch)
        self.assertEqual(delivery['edition_id'], job['edition_id'])
        self.assertEqual([(page['page_number'], page['sheet_id'], page['lines'][0]['source_line'],
                           page['device_task_id']) for page in delivery['pages']],
                         [(1, 'P10', 1, job['device_task_id']), (2, 'P20', 3, job['device_task_id'])])
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM deliveries'), 1)

    def test_repeat_sheet(self):
        job = self.make_job()
        batch = job['batch_id']
        path = f'/jobs/{batch}/sheets'
        payload = {'sheet_id': job['manifest'][0]['sheet_id']}
        first = self.http.post(path, payload)
        self.assertEqual(first[0], 200)
        self.assertEqual(first[1]['missing_pages'], [2])
        self.assertEqual(self.http.post(path, payload), first)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM received_sheets'), 1)

    def test_replay_after_ready(self):
        job = self.make_job()
        batch = job['batch_id']
        path = f'/jobs/{batch}/sheets'
        first = {'sheet_id': job['manifest'][0]['sheet_id']}
        second = {'sheet_id': job['manifest'][1]['sheet_id']}
        original = self.http.post(path, first)
        self.assertEqual(original[1]['missing_pages'], [2])
        self.assertEqual(self.http.post(path, second)[1]['missing_pages'], [])
        self.assertEqual(self.http.post(path, first), original)
        status, html = self.http.form(path, first)
        self.assertEqual(status, 200)
        self.assertIn('首次点收回执所列欠页：2', html)
        self.assertIn('欠页：无', html)
        self.assertIn('所有页面已点齐，可以交件', html)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM received_sheets'), 2)

    def test_intermediate_sheet(self):
        job = self.make_job('甲\n乙\n丙')
        batch = job['batch_id']
        for number, missing in [(2, [1, 3]), (3, [1]), (1, [])]:
            with self.subTest(page=number):
                status, result = self.http.post(f'/jobs/{batch}/sheets',
                                                {'sheet_id': job['manifest'][number - 1]['sheet_id']})
                self.assertEqual(status, 200)
                self.assertEqual(result['missing_pages'], missing)
                self.assertEqual(result['ready'], not missing)
                self.assertEqual(self.http.get(f'/jobs/{batch}/receiving')[1]['missing_pages'], missing)

    def test_no_premature_snapshot(self):
        job = self.make_job()
        batch = job['batch_id']
        self.assertEqual(self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': job['manifest'][0]['sheet_id']})[0], 200)
        status, error = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 409)
        self.assertEqual(error['missing_pages'], [2])
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM deliveries'), 0)
        self.assertEqual(self.http.get(f'/jobs/{batch}/receiving')[1]['delivery_id'], None)

    def test_restart_delivery(self):
        job = self.make_job()
        batch = job['batch_id']
        for entry in reversed(job['manifest']):
            self.assertEqual(self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': entry['sheet_id']})[0], 200)
        status, snapshot = self.http.post(f'/jobs/{batch}/deliver', {})
        self.assertEqual(status, 200)
        self.assertEqual([page['page_number'] for page in snapshot['pages']], [1, 2])
        self.proof(text='新版')
        self.restart()
        delivery_id = snapshot['delivery_id']
        self.assertEqual(self.http.get(f'/deliveries/{delivery_id}'), (200, snapshot))
        self.assertEqual(self.http.post(f'/jobs/{batch}/deliver', {}), (200, snapshot))
        self.assertEqual(self.http.get(f'/jobs/{batch}'), (200, job))
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM deliveries'), 1)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM received_sheets'), 2)
        status, html = self.http.page(f'/deliveries/{delivery_id}')
        self.assertEqual(status, 200)
        for entry in job['manifest']:
            self.assertIn(entry['sheet_id'], html)
        self.assertIn(job['device_task_id'], html)

    def test_unknown_delivery(self):
        self.assertEqual(self.http.get('/deliveries/999')[0], 404)
        status, html = self.http.page('/deliveries/999')
        self.assertEqual(status, 404)
        self.assertIn('找不到该交件号', html)
