from unittest import TestCase

from press.device import DeviceFailure, DevicePage, DeviceRequest, DeviceRig, PrintedSheet
from tests.support import WorkbenchCase


class PressTests(WorkbenchCase):
    def test_confirmed_batch(self):
        self.device.load_supply('default', ('P10', 'P20'))
        edition = self.approve_proof(self.proof(text='导览\n提示'))
        job = self.print_edition(edition)
        self.assertEqual(job['status'], 'confirmed')
        self.assertEqual(job['request']['pages'], edition['pages'])
        self.assertEqual(job['expected_pages'], [1, 2])
        self.assertEqual(job['manifest'], [{'page_number': 1, 'sheet_id': 'P10'},
                                           {'page_number': 2, 'sheet_id': 'P20'}])
        self.assertEqual(self.device.submissions[0].pages, (DevicePage(1, '导览'), DevicePage(2, '提示')))
        self.assertEqual(self.device.read_tray(), (PrintedSheet('P10', '导览'), PrintedSheet('P20', '提示')))
        self.assertEqual(self.http.get(f'/jobs/{job["batch_id"]}'), (200, job))
        self.assertEqual(job['device_task_id'], self.device.task_ids()[0])

    def test_identical_pages(self):
        job = self.make_job('同文\n同文')
        self.assertEqual(job['status'], 'confirmed')
        self.assertEqual(self.device.submissions[0].pages, (DevicePage(1, '同文'), DevicePage(2, '同文')))
        self.assertEqual([entry['page_number'] for entry in job['manifest']], [1, 2])
        self.assertEqual(len({entry['sheet_id'] for entry in job['manifest']}), 2)
        self.assertEqual([paper.text for paper in self.device.read_tray()], ['同文', '同文'])

    def test_receipt_order(self):
        self.device.load_supply('default', ('P10', 'P20'))
        self.device.queue_scenario((1, 2), manifest='reverse')
        job = self.make_job()
        self.assertEqual(job['status'], 'confirmed')
        self.assertEqual(job['manifest'], [{'page_number': 1, 'sheet_id': 'P10'},
                                           {'page_number': 2, 'sheet_id': 'P20'}])
        batch = job['batch_id']
        status, receipt = self.http.post(f'/jobs/{batch}/sheets', {'sheet_id': 'P20'})
        self.assertEqual(status, 200)
        self.assertEqual(receipt['page_number'], 2)
        self.assertEqual(receipt['missing_pages'], [1])

    def test_unconfirmed_failure(self):
        self.device.load_supply('default', ('A01', 'A02'))
        edition = self.approve_proof(self.proof(text='同文\n同文'))
        for kind, reason, count in [('failed', 'device_rejected', 0), ('lost', 'reply_lost', 1)]:
            with self.subTest(kind=kind):
                self.device.queue_scenario((1, -2), reply=kind, before_reply=1 if kind == 'lost' else None)
                job = self.print_edition(edition)
                self.assertEqual(job['status'], 'unconfirmed')
                self.assertEqual(job['reason'], reason)
                self.assertEqual(job['manifest'], [])
                self.assertIsNone(job['device_task_id'])
                self.assertEqual(job['request']['pages'], edition['pages'])
                self.assertEqual(len(self.device.read_tray()), count)
                self.assertEqual(self.http.get(f'/jobs/{job["batch_id"]}'), (200, job))
                self.assertEqual(self.scalar('SELECT status FROM press_jobs WHERE id = ?', (job['batch_id'],)),
                                 'unconfirmed')
                status, html = self.http.page(f'/jobs/{job["batch_id"]}')
                self.assertEqual(status, 200)
                self.assertIn('未确认', html)
                self.assertNotIn('办理实纸点收', html)
        self.assertEqual(self.device.read_tray(), (PrintedSheet('A01', '同文'),))

    def test_invalid_receipt(self):
        edition = self.approve_proof(self.proof())
        for manifest in ('duplicate', 'short'):
            with self.subTest(manifest=manifest):
                self.device.queue_scenario((1, 2), manifest=manifest)
                job = self.print_edition(edition)
                self.assertEqual(job['status'], 'unconfirmed')
                self.assertEqual(job['reason'], 'invalid_receipt')
                self.assertEqual(job['manifest'], [])
                self.assertEqual(job['expected_pages'], [1, 2])
                self.assertIsNone(job['device_task_id'])
                self.assertEqual(self.http.get(f'/jobs/{job["batch_id"]}'), (200, job))
        self.assertEqual(len(self.device.read_tray()), 4)

    def test_unknown_edition(self):
        before = len(self.device.submissions)
        status, _ = self.http.post('/jobs', {'edition_id': 999})
        self.assertEqual(status, 404)
        self.assertEqual(len(self.device.submissions), before)

    def test_no_batch(self):
        saved = self.make_job()
        self.assertEqual(self.http.post('/jobs', {'edition_id': 'absent'})[0], 404)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM press_jobs'), 1)
        self.assertEqual(self.http.get(f'/jobs/{saved["batch_id"]}'), (200, saved))
        self.assertEqual(self.http.get('/jobs/999')[0], 404)
        self.assertEqual(len(self.device.submissions), 1)


class DeviceTests(TestCase):
    def test_interleaved_tray_and_drain(self):
        rig = DeviceRig(serial_prefix='DEV')
        rig.load_supply('left', ('A01', 'A02'))
        rig.load_supply('right', ('B01', 'B02'))
        rig.queue_scenario((1, -2), reply='lost', before_reply=0)
        with self.assertRaises(DeviceFailure) as loss:
            rig.submit(DeviceRequest((DevicePage(1, '同文'), DevicePage(2, '同文')), 'left'))
        self.assertEqual(loss.exception.reason, 'reply_lost')
        left = rig.task_ids()[0]
        self.assertFalse(rig.observe_drain(left))
        right = rig.submit(DeviceRequest((DevicePage(1, '另文'), DevicePage(2, '同文')), 'right'))
        self.assertTrue(rig.observe_drain(right.task_id))
        self.assertFalse(rig.advance(left))
        self.assertTrue(rig.advance(left))
        self.assertEqual(rig.read_tray(), (PrintedSheet('B01', '另文'), PrintedSheet('B02', '同文'),
                                          PrintedSheet('A01', '同文')))
        self.assertTrue(rig.observe_drain(left))
        self.assertTrue(rig.advance(left, 2))
        self.assertEqual(len(rig.read_tray()), 3)

    def test_named_stock_does_not_substitute(self):
        rig = DeviceRig(serial_prefix='DEV')
        rig.load_supply('selected', ('X01',))
        rig.load_supply('alternate', ('Y01',))
        request = DeviceRequest((DevicePage(1, '正文\n行尾'),), 'selected')
        self.assertEqual(rig.submit(request).entries, ((1, 'X01'),))
        with self.assertRaises(DeviceFailure) as failure:
            rig.submit(request)
        self.assertEqual(failure.exception.reason, 'out_of_paper')
        self.assertEqual(rig.read_tray(), (PrintedSheet('X01', '正文\n行尾'),))
        first = DeviceRequest((DevicePage(1, '另稿'),), 'alternate')
        self.assertEqual(rig.submit(first).entries, ((1, 'Y01'),))
        with self.assertRaises(ValueError):
            rig.load_supply('another', ('X01',))
