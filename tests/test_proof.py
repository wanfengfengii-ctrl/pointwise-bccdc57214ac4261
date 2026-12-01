from tests.support import WorkbenchCase


class ProofTests(WorkbenchCase):
    def test_page_sources(self):
        proof = self.proof(text='甲乙丙丁戊己庚', width=3, height=2)
        self.assertEqual(proof['page_count'], 2)
        self.assertEqual([page['page_number'] for page in proof['pages']], [1, 2])
        self.assertEqual([page['text'] for page in proof['pages']], ['甲乙丙\n丁戊己', '庚'])
        lines = [line for page in proof['pages'] for line in page['lines']]
        self.assertEqual([(line['section_id'], line['source_line']) for line in lines], [('s1', 1)] * 3)

    def test_unicode_codepoints(self):
        proof = self.proof(text='甲𠀋乙🙂丙丁戊', width=3, height=2)
        self.assertEqual([page['text'] for page in proof['pages']], ['甲𠀋乙\n🙂丙丁', '戊'])
        lines = [line for page in proof['pages'] for line in page['lines']]
        self.assertEqual([len(line['text']) for line in lines], [3, 3, 1])
        self.assertEqual([line['source_line'] for line in lines], [1, 1, 1])

    def test_section_sources(self):
        status, proof = self.http.post('/drafts', {
            'draft_id': 'guide', 'width': 3, 'height': 2,
            'sections': [{'title': '展签', 'text': '甲乙丙丁戊己庚'}, {'title': '展签', 'text': '辛壬'}],
        })
        self.assertEqual(status, 200)
        self.assertEqual(proof['pages'][1]['lines'], [
            {'section_id': 's1', 'section_title': '展签', 'source_line': 1, 'text': '庚'},
            {'section_id': 's2', 'section_title': '展签', 'source_line': 1, 'text': '辛壬'},
        ])
        status, html = self.http.page('/drafts/guide/review')
        self.assertEqual(status, 200)
        self.assertIn('展签（s1）第 1 行', html)
        self.assertIn('展签（s2）第 1 行', html)

    def test_empty_document(self):
        status, html = self.http.form('/drafts', {'draft_id': 'guide', 'width': '3', 'height': '2',
                                                 'manuscript': '# 展签\n\n'})
        self.assertEqual(status, 422)
        self.assertIn('至少需要一条非空源行', html)
        self.assertNotIn('批准并冻结所见校样', html)
        self.assertEqual(self.http.get('/drafts/guide/proof')[0], 404)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM draft_revisions'), 0)
        saved = self.proof()
        self.assertEqual(self.http.form('/drafts', {'draft_id': 'guide', 'width': '3', 'height': '2'})[0], 422)
        self.assertEqual(self.http.get('/drafts/guide/proof'), (200, saved))

    def test_invalid_dimensions(self):
        saved = self.proof()
        base = {'draft_id': 'guide', 'width': 3, 'height': 2,
                'sections': [{'title': '甲', 'text': '正文'}]}
        for field, value in [('width', 0), ('height', -1), ('width', 2.5), ('height', '2'),
                             ('height', True), ('width', None)]:
            with self.subTest(field=field, value=value):
                status, error = self.http.post('/drafts', {**base, field: value})
                self.assertEqual(status, 422)
                self.assertEqual(error['error'], 'invalid_proof')
        for value in ('0', '-1', '2.5'):
            with self.subTest(form=value):
                status, _ = self.http.form('/drafts', {'draft_id': 'guide', 'width': '3', 'height': value,
                                                       'manuscript': '# 甲\n正文'})
                self.assertEqual(status, 422)
        self.assertEqual(self.http.get('/drafts/guide/proof'), (200, saved))
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM draft_revisions'), 1)

    def test_line_numbers_and_normalized_input(self):
        status, first = self.http.form('/drafts', {
            'draft_id': 'guide', 'width': '8', 'height': '5',
            'manuscript': '# 栏目\r\n甲\r\n\r\n  乙\r\n\\# 丙\r\n',
        })
        self.assertEqual(status, 200, first)
        status, current = self.http.get('/drafts/guide/proof')
        self.assertEqual(status, 200)
        self.assertEqual([(line['source_line'], line['text']) for line in current['pages'][0]['lines']],
                         [(1, '甲'), (3, '  乙'), (4, '# 丙')])
        status, equivalent = self.http.post('/drafts', {
            'draft_id': 'guide', 'width': 8, 'height': 5,
            'sections': [{'title': '栏目', 'text': '甲\n\n  乙\n# 丙'}],
        })
        self.assertEqual((status, equivalent), (200, current))
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM draft_revisions'), 1)
