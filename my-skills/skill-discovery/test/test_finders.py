"""四个渠道的离线回归。只模拟公开接口，不访问网络。"""
import io
import json
import subprocess
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from scripts import discover as d


class FinderRegression(unittest.TestCase):
    def test_retry_tls_timeout_then_recover(self):
        replies = [subprocess.CompletedProcess([], 35, '', 'curl: (35) SSL_connect'),
                   subprocess.TimeoutExpired('curl', 25), subprocess.CompletedProcess([], 0, 'ok', '')]
        with patch.object(d.subprocess, 'run', side_effect=replies) as call, patch('time.sleep'):
            self.assertEqual(d.output('curl'), 'ok')
            self.assertEqual(call.call_count, 3)

    def test_retry_stops(self):
        for status, count in [(35, 3), (22, 1)]:
            with patch.object(d.subprocess, 'run', return_value=subprocess.CompletedProcess(
                    [], status, '', 'connection failed')) as call, patch('time.sleep'):
                with self.assertRaises(ValueError):
                    d.output('curl')
                self.assertEqual(call.call_count, count)

    def test_github_known_repo_empty_and_incomplete(self):
        for q in ('repo:a/b path:moodboard-research', 'moodboard repo:a/b'):
            with patch.object(d, 'run', side_effect=[
                    dict(items=[], incomplete_results=True), dict(private=False, full_name='a/b'),
                    dict(sha='abc', tree=[dict(type='blob', path=p) for p in
                         ['moodboard-research/SKILL.md', 'other/SKILL.md', 'moodboard/file.py']])]):
                r=d.collect([('github', q)], 5)
                self.assertEqual([i['id'] for i in r['candidates']], ['a/b/moodboard-research/SKILL.md'])
                self.assertTrue(r['coverage'][0]['warnings'])

    def test_github_partial_is_not_empty(self):
        with patch.object(d,'run',return_value=dict(items=[], incomplete_results=True)):
            r=d.collect([('github','photo')],5)
        self.assertEqual(r['coverage'][0]['status'],'partial')

    def test_no_private_tree(self):
        with patch.object(d,'run',side_effect=[dict(items=[]),dict(private=True)]) as call:
            r=d.collect([('github','repo:x/y path:photo')],5)
        self.assertFalse(r['candidates'])
        self.assertEqual(call.call_count,2)
        self.assertNotEqual(r['coverage'][0]['status'],'empty')

    def test_skills_preview_fallback_and_zero(self):
        with patch.object(d,'get',side_effect=[ValueError('TLS'),dict(skills=[
                dict(id='a/b/c',source='a/b',skillId='c',installs=0)])]), patch.object(
                    d,'output',side_effect=[ValueError('SSL'),'<div class="prose abc">Design</div>']) as read:
            i=d.collect([('skills.sh','c')],1)['candidates'][0]
            d.enrich([i], 20)
        self.assertEqual(i['installs'],0)
        self.assertEqual(i['skill_content'],'Design')
        self.assertIn('https://skills.sh/a/b/c',read.call_args.args)
        self.assertTrue(i['warnings'])

    def test_skillhub_read_file_for_missing_overview(self):
        i=d.normalized('skillhub',dict(id='@a/x',name='产品设计'),'now')
        with patch.object(d,'api',side_effect=[
                dict(namespace=dict(canonicalName='@a/x'),skill=dict(slug='x',stats=dict(installs=0))),
                dict(total=0,items=[]),dict(total=0,items=[])]),patch.object(
                    d,'output',return_value='---\nname: x\n---\nHello') as fetch:
            d.enrich([i],20)
        self.assertIn('namespace=a',fetch.call_args.args[-1])
        self.assertIn('path=SKILL.md',fetch.call_args.args[-1])
        self.assertEqual(i['detail_status'],'ok')
        self.assertIn('Hello',i['skill_content'])

    def test_skillhub_missing_content_keeps_metrics(self):
        i=d.normalized('skillhub',dict(id='@a/x',name='X'),'now')
        with patch.object(d, 'api',side_effect=[
                dict(namespace=dict(canonicalName='@a/x'),skill=dict(slug='x', stats=dict(downloads=8))),
                dict(total=0,items=[]),dict(total=0,items=[])]),patch.object(d,'output',return_value='<html>'):
            d.enrich([i],20)
        self.assertEqual(i['downloads'],8)
        self.assertEqual(i['detail_status'],'partial')
        self.assertIsNone(i['skill_content'])

    def test_skillhub_different_namespace(self):
        i=d.normalized('skillhub',dict(id='@a/x',name='X'),'now')
        with patch.object(d,'api',return_value=dict(namespace=dict(canonicalName='@b/x'),skill=dict(slug='x'))):
            d.enrich([i],20)
        self.assertEqual(i['detail_status'],'failed')

    def test_clawhub_native_keeps_metrics(self):
        native=dict(skill=dict(stats=dict(stars=2,comments=0,installs=0)))
        row=dict(slug='abc',id='clawhub:1',native=native,source='clawhub',downloads=40,
                 metrics=dict(rolling60DayInstalls=0,bookmarks=2))
        with patch.object(d,'get',return_value=dict(results=[row])):
            i=d.collect([('clawhub','abc')],5)['candidates'][0]
        self.assertEqual((i['installs'],i['stars'],i['comment_count'],i['downloads']),(0,2,0,40))
        self.assertEqual(i['installs_60d'],0)

    def test_clawhub_mirror_routes_to_real_source(self):
        row=dict(slug='c',source='skills-sh',id='skills-sh:a/b/c',downloads=100,
                 sourceIdentity=dict(id='a/b/c',lifetimeInstalls=100),ownerHandle='a')
        with patch.object(d,'get',return_value=dict(results=[row])),patch.object(
                d,'output',return_value='<div class="prose abc">Mirror</div>') as fetch:
            i=d.collect([('clawhub','c')],1)['candidates'][0]
            d.enrich([i],20)
        self.assertEqual(i['installs'],100)
        self.assertIsNone(i['downloads'])
        self.assertEqual(i['id'],row['id'])
        self.assertEqual(i['detail_status'],'ok')
        self.assertIn('https://www.skills.sh/a/b/c',fetch.call_args.args)

    def test_full_cli_keeps_every_candidate_and_fails_on_partial(self):
        def detail(row, limit):
            if row['id']=='b':
                raise ValueError('unavailable')
            row['skill_content']='ok'
        finder=d.Finder(lambda q,n: ([dict(id='a'),dict(id='b')],[]),detail)
        with patch.dict(d.FINDERS,{'mock':finder}), patch('sys.argv',['discover','mock=demo']),redirect_stdout(io.StringIO()) as out:
            status=d.main()
        r=json.loads(out.getvalue())
        self.assertNotEqual(status,0)
        self.assertEqual([i['detail_status'] for i in r['candidates']],['ok','failed'])

    def test_repo_stars_separate_and_cached(self):
        items = [dict(github_url='https://github.com/a/b', stars=1, detail_status='ok') for _ in range(2)]
        with patch.object(d,'run',return_value=dict(private=False, full_name='A/B', stargazers_count=88)) as api:
            d.repository_facts(items,None)
        self.assertEqual(api.call_count,1)
        self.assertTrue(all(i['stars']==1 and i['github_stars']==88 for i in items))

    def test_rate_limit_is_not_retried(self):
        with patch.object(d.subprocess,'run',return_value=subprocess.CompletedProcess(
                [],22,'','curl: (22) The requested URL returned error: 429')) as call:
            with self.assertRaises(ValueError):
                d.output('curl')
            self.assertEqual(call.call_count,1)

    def test_comment_failure_keeps_other_sample(self):
        i=dict(warnings=[])
        with patch.object(d,'api',side_effect=[ValueError('timeout'),dict(total=1,items=[
                dict(id=3,content='ok',createdAt=1000)])]):
            d.sample_comments(i,'url?',20)
        self.assertEqual(i['comments_status'],'partial')
        self.assertEqual(i['comments'][0]['id'],3)

    def test_github_truncated_tree_is_not_complete(self):
        with patch.object(d,'run',side_effect=[
                dict(items=[]),dict(private=False,full_name='a/b'),
                dict(sha='abc',tree=[dict(type='blob',path='xy/SKILL.md')],truncated=True)]):
            r=d.collect([('github','repo:a/b path:xy')],2)
        self.assertEqual(r['coverage'][0]['status'],'partial')
        self.assertEqual(len(r['candidates']),1)

    def test_missing_channel_is_reported(self):
        with patch.object(d,'get',return_value=dict(skills=[])), patch('sys.argv',
                ['discover','--require-all','skills.sh=photo']),redirect_stdout(io.StringIO()) as out:
            status=d.main()
        self.assertNotEqual(status,0)
        self.assertEqual(set(json.loads(out.getvalue())['summary']['missing_finders']),
                         {'github','clawhub','skillhub'})

    def test_four_channel_run_does_not_stop_after_failed_search(self):
        jobs = [s+'=art' for s in d.FINDERS]
        def search(q,n):
            return [dict(id='x',name='x')],[]
        def detail(row,limit):
            row['skill_content']='ok'
        with patch.dict(d.FINDERS, {s:d.Finder(search,detail) for s in d.FINDERS}), patch.object(
                d,'check_github',return_value='missing gh'),patch('sys.argv',
                ['discover','--require-all']+jobs), redirect_stdout(io.StringIO()) as out:
            status=d.main()
        r=json.loads(out.getvalue())
        self.assertEqual(status,1)
        self.assertEqual(r['summary']['queries_incomplete'],1)
        self.assertEqual(len(r['candidates']),3)
        self.assertEqual(len(r['coverage']),4)

    def test_keyword_fallback_does_not_claim_full_text_coverage(self):
        with patch.object(d,'run',side_effect=[
                dict(items=[]),dict(private=False,full_name='a/b'),
                dict(sha='abc',tree=[dict(type='blob',path='xy/SKILL.md')],truncated=False)]):
            r=d.collect([('github','repo:a/b xy')],2)
        self.assertEqual(r['coverage'][0]['status'],'partial')
        self.assertEqual(r['candidates'][0]['matched_by'],'tree_path')

    def test_clawhub_external_identity_conflict(self):
        i=d.normalized('clawhub',dict(id='skills-sh:a/b/c',owner='other',name='c'),'now')
        with patch.object(d,'output') as call:
            d.enrich([i],10)
        call.assert_not_called()
        self.assertEqual(i['detail_status'],'failed')

    def test_two_failed_hosts_fallback_only_on_unique_verified_source(self):
        for count, declared, truncated, status in [(1,'c',False,'ok'),(1,'other',False,'failed'),
                                                 (2,'c',False,'failed'),(1,'c',True,'failed')]:
            with self.subTest(count=count, declared=declared, truncated=truncated):
                item = d.normalized('skills.sh',dict(id='a/b/c',source_hint='a/b',name='c',installs=20),'now')
                hits = [dict(path=f'{i}/c/SKILL.md') for i in range(count)]
                def details(record,limit):
                    record.update(declared_name=declared,skill_content='public',content_scope='SKILL.md')
                with patch.object(d,'output',side_effect=ValueError('TLS')), patch.object(
                        d,'check_github',return_value=None), patch.object(
                        d,'github_tree',return_value=(hits,truncated)), patch.object(
                        d,'gh_details',side_effect=details):
                    d.enrich([item],20)
                self.assertEqual(item['detail_status'],status)
                self.assertEqual(item['installs'],20)
                self.assertEqual(item['skill_content'],'public' if status=='ok' else None)
