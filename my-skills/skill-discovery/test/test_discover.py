import unittest
from unittest.mock import patch

from scripts import discover as d


class Discovery(unittest.TestCase):
    def test_identity(self):
        def sample(q, limit):
            return [dict(id='a/x', name='x', installs=0), dict(id='b/x', name='x')], []
        with patch.dict(d.FINDERS, dict(one=d.Finder(sample, None), two=d.Finder(sample, None))):
            r = d.collect([('one', '图'), ('one', 'photo'), ('two', '图')], 5)
        self.assertEqual(len(r['candidates']), 4)
        self.assertEqual(r['candidates'][0]['queries'], ['图', 'photo'])
        self.assertEqual(r['candidates'][0]['installs'], 0)
        self.assertIsNone(r["candidates"][1]["installs"])

    def test_failure_isolation(self):
        with patch.object(d, 'run', side_effect=[FileNotFoundError(), {'skills': []}, {},
                                                 {'results': [dict(id='m', slug='x')]}]):
            r = d.collect([(x, 'test') for x in ('skillhub', 'skills.sh', 'github', 'clawhub')], 3)
        self.assertEqual([s['status'] for s in r['coverage']], ['failed','empty','failed','ok'])
        self.assertEqual(r['candidates'][0]['id'], 'm')

    def test_github(self):
        items = [dict(repository=dict(full_name='Owner/REPO', private=flag), path=p, html_url='url')
                 for flag, p in [(True,'a'), (None,'b'), (False,'one/SKILL.md'), (False,'two/SKILL.md')]]
        with patch.object(d, 'run', return_value=dict(items=items)) as call:
            rows, warnings = d.github('poster', 5)
        self.assertNotIn('is:public', ' '.join(call.call_args.args))
        self.assertEqual([r['id'] for r in rows], ['owner/repo/one/SKILL.md','owner/repo/two/SKILL.md'])
        self.assertTrue(warnings)

    def test_skillhub_namespace(self):
        results = [dict(slug='x', name='X', namespace=dict(canonicalName=key)) for key in ('@a/x','@b/x')]
        with patch.object(d, 'run', return_value=dict(results=results)):
            r = d.collect([('skillhub', '海报')], 3)
        self.assertEqual([s['id'] for s in r['candidates']], ['@a/x','@b/x'])

    def test_no_ranking(self):
        s = dict(id='acme/tools/new', skillId='new', source='acme/tools')
        with patch.object(d, 'run', return_value=dict(skills=[s, dict(s, id='b', installs=10000)])):
            rows, _ = d.skills_sh('poster', 5)
        self.assertEqual(rows[0]['id'], s['id'])
        self.assertIsNone(rows[0]['installs'])

    def test_comments_bounded_and_mixed(self):
        def page(ids):
            return dict(total=120, items=[dict(id=n, content=str(n)) for n in ids])
        item = dict(comment_count=0, warnings=[])
        with patch.object(d, 'api', side_effect=[page(range(20)), page([0]+list(range(30,49)))]):
            d.sample_comments(item, 'endpoint?', 20)
        self.assertEqual(len({c['id'] for c in item['comments']}), 20)
        self.assertEqual(len(item['comments']), 20)
        self.assertEqual(item['listing_comment_count'], 0)
        self.assertEqual(item['comment_count'], 120)
        self.assertEqual({c['order'] for c in item['comments']}, {'hot','new'})

    def test_comments_failed_not_empty(self):
        item = dict(comment_count=4, warnings=[])
        with patch.object(d, 'api', side_effect=ValueError()):
            d.sample_comments(item, 'endpoint?', 20)
        self.assertIsNone(item['comments'])
        self.assertEqual(item['comments_status'], 'failed')
        self.assertEqual(item['comment_count'], 4)

    def test_detail_ownership(self):
        item = d.normalized('clawhub', dict(owner='first', name='a', downloads=3), 'now')
        with patch.object(d,'api',return_value=dict(owner=dict(handle='other'))):
            d.enrich([item], 20)
        self.assertEqual(item['detail_status'], 'failed')
        self.assertEqual(item['downloads'], 3)

    def test_merge_evidence(self):
        common = dict(name='abc',github_url='https://github.com/team/tools',skill_content='text '*50)
        gh = dict(common, source='github', id='1', path='skills/abc/SKILL.md',declared_name='abc')
        listing = dict(common, source='skills.sh',id='2')
        distinct = dict(common,source='skillhub',id='3',github_url=None)
        self.assertEqual(len(d.merge([listing,gh,distinct])),2)
        other = dict(gh,id='4',path='more/abc/SKILL.md')
        self.assertEqual(len(d.merge([listing,gh,other])),3)
        self.assertEqual(len(d.merge([dict(listing,skill_content='different '*50),gh])),2)

    def test_finder_contract(self):
        item = d.normalized('skillhub',dict(id='@a/x',name='X'), 'now')
        with patch.object(d,'api',side_effect=[
                dict(namespace=dict(canonicalName='@a/x'),skill=dict(slug='x',description='test',stats=dict(downloads=3))),
                dict(total=0,items=[]),dict(total=0,items=[])]):
            d.enrich([item], 20)
        self.assertEqual(item['comments_status'],'empty')
        self.assertEqual(item['downloads'],3)
        self.assertIsNone(item['github_url'])
