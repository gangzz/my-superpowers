import copy
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import evaluate as e


def batch():
    return dict(summary=dict(complete=True, candidates=4),
                coverage=[dict(source=s, status='ok') for s in e.FINDERS],
                candidates=[dict(source=s, id='same', skill_content='body', detail_status='ok')
                            for s in e.FINDERS])


class Evaluation(unittest.TestCase):
    def setUp(self):
        self.batch = batch()
        self.data = e.prepare([self.batch])
        self.report = e.template(self.data)
        self.report.update(goal='餐饮案例', case='冬阴功汤上新')
        for r in self.report['reviews']:
            r.update(decision='排除', reason='只能生图，不能查来源', evidence='示例 SKILL.md 功能范围')
        self.first = self.report['reviews'][0]
        self.first.update(decision='深评', reason='有来源记录', analysis={
            'fit':'支持按行业搜图', 'effect':'仅查阅示例', 'adoption':'样例没有平台数据',
            'maintenance':'只有首发', 'feedback':'没有可核实的评论', 'requirements':'需联网',
            'next_test':'核对一张图的原作者', 'verdict':'拆解'})

    def ready(self):
        return e.check(self.data,self.report)['ready_for_delivery']

    def test_complete(self):
        self.assertTrue(self.ready())

    def test_missing(self):
        self.report['reviews'].pop()
        self.assertFalse(self.ready())

    def test_duplicate_and_unknown(self):
        for identity in ['same','unknown']:
            with self.subTest(identity=identity):
                self.report['reviews'][-1] = dict(self.first, id=identity)
                self.assertFalse(self.ready())

    def test_no_reason_or_evidence(self):
        for field in ('decision','reason','evidence'):
            report=copy.deepcopy(self.report)
            report['reviews'][1][field]=' '
            self.assertFalse(e.check(self.data,report)['ready_for_delivery'])

    def test_pending(self):
        self.report['reviews'][2]['decision']='待补证'
        self.assertFalse(self.ready())

    def test_each_dimension_required(self):
        for field in (*e.FIELDS, 'verdict'):
            with self.subTest(field=field):
                report=copy.deepcopy(self.report)
                del report['reviews'][0]['analysis'][field]
                self.assertFalse(e.check(self.data,report)['ready_for_delivery'])

    def test_reject_stale_analysis(self):
        self.first['decision']='排除'
        self.assertFalse(self.ready())

    def test_stale_batch(self):
        self.batch['candidates'][0]['skill_content']='updated'
        self.assertFalse(e.check(e.prepare([self.batch]),self.report)['ready_for_delivery'])

    def test_incomplete_collection(self):
        for field in ('coverage','candidates','summary'):
            b=batch()
            if field == 'coverage':
                b[field].pop()
            if field == 'candidates':
                b[field][0]['detail_status']='partial'
            if field == 'summary':
                b[field]['complete']=False
            data=e.prepare([b])
            r=dict(self.report,batch_sha256=data[1])
            self.assertFalse(e.check(data,r)['ready_for_delivery'])

    def test_duplicate_batch_keeps_distinct_origins(self):
        data=e.prepare([self.batch,self.batch])
        self.assertEqual(len(e.template(data)['reviews']),4)

    def test_empty_search_is_not_a_recommendation(self):
        self.batch.update(candidates=[],summary=dict(candidates=0,complete=True))
        data=e.prepare([self.batch])
        self.assertFalse(e.check(data,dict(e.template(data),goal='test',case='test'))['ready_for_delivery'])

    def test_cli_rejects_missing_reviews(self):
        with TemporaryDirectory() as folder:
            search,review=Path(folder)/'search.json',Path(folder)/'review.json'
            search.write_text(json.dumps(self.batch))
            with patch('sys.argv',['evaluate',str(search),'--check',str(review)]):
                for value,expected in [('{}',1),(json.dumps(e.template(self.data)),1),(json.dumps(self.report),0)]:
                    review.write_text(value)
                    with redirect_stdout(io.StringIO()) as out:
                        self.assertEqual(e.main(),expected)
                    self.assertEqual(json.loads(out.getvalue())['ready_for_delivery'],expected==0)
