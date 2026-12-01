from tests.support import WorkbenchCase


class EditionTests(WorkbenchCase):
    def test_stale_approval(self):
        original = self.proof(text='旧说明\n原提示')
        original_edition = self.approve_proof(original)
        status, review = self.http.page('/drafts/guide/review')
        self.assertEqual(status, 200)
        self.assertIn(f'name="proof_id" value="{original["proof_id"]}"', review)
        self.assertIn('旧说明', review)
        current = self.proof(text='改后的说明')
        status, html = self.http.form('/drafts/guide/approve', {'proof_id': original['proof_id']})
        self.assertEqual(status, 409)
        self.assertIn(original['proof_id'], html)
        self.assertIn(current['proof_id'], html)
        self.assertIn('重新查看当前校样', html)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM editions'), 1)
        self.assertEqual(self.http.get(f'/editions/{original_edition["edition_id"]}'), (200, original_edition))
        updated = self.approve_proof(current)
        self.assertEqual(updated['pages'][0]['text'], '改后的说明')

    def test_size_change(self):
        earlier = self.proof(text='原展签\n原提示', width=4, height=1)
        current = self.proof(text='原展签\n原提示', width=4, height=2)
        status, body = self.http.post('/drafts/guide/approve', {'proof_id': earlier['proof_id']})
        self.assertEqual(status, 409)
        self.assertEqual(body['seen_proof_id'], earlier['proof_id'])
        self.assertEqual(body['current_proof_id'], current['proof_id'])
        self.assertEqual(current['revision'], earlier['revision'] + 1)
        self.assertEqual(current['page_count'], 1)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM editions'), 0)

    def test_frozen_read(self):
        proof = self.proof(text='第一行\n\n第三行')
        edition = self.approve_proof(proof)
        self.proof(text='替换后的稿', height=4)
        self.assertEqual(self.http.get(f'/editions/{edition["edition_id"]}'), (200, edition))
        self.assertEqual([page['page_number'] for page in edition['pages']], [1, 2])
        self.assertEqual([page['text'] for page in edition['pages']], ['第一行', '第三行'])
        self.assertEqual([page['lines'][0]['source_line'] for page in edition['pages']], [1, 3])
        self.assertEqual(edition['proof_id'], proof['proof_id'])

    def test_restart_read(self):
        original = self.proof(text='原栏目\n原提示')
        edition = self.approve_proof(original)
        revised = self.proof(text='另一期活动', height=3)
        self.restart()
        self.assertEqual(self.http.get('/drafts/guide/proof'), (200, revised))
        self.assertEqual(self.http.get(f'/editions/{edition["edition_id"]}'), (200, edition))
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM draft_revisions'), 2)

    def test_unknown_edition(self):
        self.assertEqual(self.http.get('/editions/999')[0], 404)
        status, html = self.http.page('/editions/999')
        self.assertEqual(status, 404)
        self.assertIn('找不到该印样', html)
