"""显式联网回归。从 Skill 目录运行 python3 -B -m unittest discover -s test -p live_finders.py -v。"""
import unittest
from scripts import discover as d


class LiveFinders(unittest.TestCase):
    def lookup(self, source, query, accept):
        auth = d.check_github() if source == 'github' else None
        result = d.collect([(source, query)], 10, auth)
        check = result['coverage'][0]
        self.assertEqual(check['status'], 'ok', check)
        rows = result['candidates']
        row = next((r for r in rows if accept(r)), None)
        self.assertIsNotNone(row, (check, [r['id'] for r in rows]))
        d.enrich([row], 10)
        if row.get('github_url'):
            d.repository_facts([row], auth if source == 'github' else d.check_github())
        self.assertEqual(row['detail_status'], 'ok', row['warnings'])
        self.assertTrue(row['skill_content'])
        self.assertTrue(row['url'].startswith('https://'))
        return row

    def test_github_known_files(self):
        for repo, name in [('Saad-ISAA/saad-claude-skills','moodboard-research'),
                           ('SkillMedev/skills','moodboard-builder'), ('Fize/spectra','design-deep-research')]:
            with self.subTest(repo=repo):
                row = self.lookup('github', f'repo:{repo} path:{name}',
                                  lambda r: r['repo'].lower()==repo.lower() and r['name']==name)
                self.assertIsInstance(row['github_stars'],int)
                self.assertTrue(row['commits'])
                self.assertTrue(row['declared_name'])

    def test_skills_sh(self):
        row = self.lookup('skills.sh','find-references',lambda r: r['id']=='varghq/skills/find-references')
        self.assertIsInstance(row['installs'], int)
        self.assertIsInstance(row['github_stars'], int)
        self.assertIn(row['content_scope'], ('平台预览','SKILL.md'))
        if row['content_scope']=='SKILL.md':
            self.assertEqual(row['declared_name'],row['name'])
            self.assertIn('github.com/',row['content_url'])

    def test_skillhub(self):
        row = self.lookup('skillhub','设计灵感', lambda r: r['id']=='@org-b6kzcl68/gather')
        self.assertIsInstance(row['downloads'], int)
        self.assertIn(row['comments_status'], ('sampled','empty'))
        self.assertIn('gather',row['skill_content'])

    def test_clawhub(self):
        row = self.lookup('clawhub','find-references',
                          lambda r: r.get('owner')=='vargai' and r['name']=='find-references')
        self.assertIsInstance(row['downloads'],int)
        self.assertIsInstance(row['installs'],int)

    def test_clawhub_external(self):
        row = self.lookup('clawhub','find-references', lambda r: r.get('origin')=='skills-sh')
        if row['content_scope']=='平台预览':
            self.assertIn('skills.sh/',row['content_url'])
        else:
            self.assertEqual(row['declared_name'],row['name'])
            self.assertIn('github.com/',row['content_url'])
        self.assertIsInstance(row['installs'],int)
        self.assertIsNone(row['downloads'])
