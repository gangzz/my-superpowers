"""跨渠道查询公开 Skill。仅收集候选与出处，不评分或安装。"""
import argparse
import base64
import html
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
import json
import subprocess
import sys
from datetime import datetime, timezone
from urllib.parse import quote, urlencode


def output(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=25)
    if result.returncode:
        raise ValueError(result.stderr.strip()[:220] or f'{args[0]} exit {result.returncode}')
    return result.stdout


def run(*args):
    return json.loads(output(*args))


def get(url, query, limit):
    return run('curl', '-fsS', '--max-time', '20', url + '?' + urlencode(dict(q=query, limit=limit)))


def skills_sh(query, limit):
    try:
        data = get('https://www.skills.sh/api/search', query, limit)
    except ERRORS:
        data = get('https://skills.sh/api/search', query, limit)
    return [dict(id=s['id'], name=s['skillId'], url='https://skills.sh/' + quote(s['id']),
                 source_hint=s['source'], installs=s.get('installs')) for s in data['skills']], []


def github(query, limit):
    data = run('gh', 'api', '-X', 'GET', 'search/code', '-f', 'q=' + query + ' filename:SKILL.md',
               '-F', f'per_page={limit}')
    rows = []
    for s in data['items']:
        if s['repository'].get('private') is not False:
            continue
        repo, path = s['repository']['full_name'], s['path']
        rows.append(dict(id=repo.lower() + '/' + path, name=path.split('/')[-2] if '/' in path else repo,
                         repo=repo, path=path, url=s['html_url'], github_url='https://github.com/' + repo,
                         author=repo.split('/')[0]))
    warnings = ['GitHub 返回不完整结果'] if data.get('incomplete_results') else []
    if len(rows) < len(data['items']):
        warnings.append('已跳过无法确认公开的条目')
    return rows, warnings


def skillhub(query, limit):
    data = run('skillhub', '--skip-self-upgrade', 'search', '--json', '--search-limit', str(limit), '--', query)
    rows = []
    for s in data['results']:
        key = (s.get('namespace') or {}).get('canonicalName') or s['slug']
        rows.append(dict(id=key, name=s['name'], version=s.get('version'),
                         url='https://skillhub.cn/skills/' + quote(key, safe='@/'),
                         summary=(s.get('description') or '')[:260]))
    return rows, data.get('warnings') or []


def clawhub(query, limit):
    data = get('https://clawhub.ai/api/v1/search', query, limit)
    rows = []
    for s in data['results']:
        owner = s.get('ownerHandle')
        url = s.get('canonicalUrl') or s.get('links', {}).get('canonical')
        rows.append(dict(id=s.get('id') or ((owner + '/') if owner else '') + s['slug'],
                         name=s['slug'], owner=owner, summary=(s.get('summary') or '')[:260],
                         url='https://clawhub.ai' + url if url and url.startswith('/') else url,
                         downloads=s.get('downloads'), updated_at_ms=s.get('updatedAt')))
    return rows, []


ERRORS = (OSError, subprocess.TimeoutExpired, ValueError, TypeError, AttributeError, KeyError, IndexError, OverflowError)
FIELDS = ('description author url github_url installs downloads stars favorites created_at updated_at '
          'version rating rating_count comment_count comments skill_content examples').split()


def normalized(source, row, stamp):
    item = dict.fromkeys(FIELDS)
    item.update(row)
    item.update(source=source, collected_at=stamp, queries=[], warnings=[], comments_status='unavailable')
    item['description'] = item.pop('summary', None) or item['description']
    item['author'] = item.get('owner') or item['author']
    item['updated_at'] = utc(item.get('updated_at_ms')) or item['updated_at']
    return item


def utc(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat() if value else None
    return value


def component(value):
    if not re.fullmatch(r'[\w.-]+', value) or value in ('.', '..'):
        raise ValueError('平台标识不合法')
    return quote(value)


def api(url):
    return run('curl', '-fsSL', '--max-time', '18', url)


def page_details(item, limit):
    key = '/'.join(component(part) for part in item['id'].split('/'))
    page = output('curl', '-fsSL', '--max-time', '18', 'https://www.skills.sh/' + key)
    prose = re.search(r'<div class="prose [^>]*>(.*?)</div>', page, re.S)
    if not prose:
        raise ValueError('未找到平台公开说明')
    content = html.unescape(re.sub('<[^>]+>', '', prose[1])).strip()
    item.update(skill_content=content, description=content[:450], content_scope='平台预览')
    hint = item.get('source_hint', '')
    if re.fullmatch(r'[\w.-]+/[\w.-]+', hint) and 'github.com/' + hint + '"' in page:
        item.update(author=hint.split('/')[0], github_url='https://github.com/' + hint)
    weekly = re.search('aria-label="Weekly installs: ([0-9, ]+)"', page)
    if weekly:
        item['weekly_installs_display'] = weekly[1]


def gh_details(item, limit):
    repo = item['repo']
    if not re.fullmatch(r'[\w.-]+/[\w.-]+', repo) or '..' in repo:
        raise ValueError('仓库标识不合法')
    path = item['path']
    if '..' in path.split('/') or not path.endswith('SKILL.md'):
        raise ValueError('文件路径不合法')
    endpoint = 'repos/' + repo
    meta = run('gh', 'api', endpoint)
    if meta.get('private') is not False:
        raise ValueError('无法确认公开状态')
    item.update(github_url=meta['html_url'], author=meta['owner']['login'],
                stars=meta['stargazers_count'], stars_scope='GitHub 仓库',
                repo_created_at=meta['created_at'], archived=meta['archived'])
    file = run('gh', 'api', endpoint + '/contents/' + quote(path))
    body = base64.b64decode(file['content']).decode()
    name = re.search(r'^name:\s*([^\n]+)', body, re.M)
    summary = re.search(r'^description:\s*([^\n]+)', body, re.M)
    item.update(skill_content=body, declared_name=name[1].strip(' "\'') if name else None,
                description=summary[1] if summary else body[:300], content_url=file['html_url'])
    history = run('gh', 'api', '-X', 'GET', endpoint + '/commits', '-f', 'path=' + path, '-F', 'per_page=3')
    item['commits'] = [dict(date=h['commit']['committer']['date'], title=h['commit']['message'][:180],
                            url=h['html_url']) for h in history]
    if history:
        item.update(updated_at=item['commits'][0]['date'], updated_scope='SKILL.md 最近提交')


def marketplace(item, data):
    s = data['skill']
    stats = s.get('stats') or {}
    item.update(author=(data.get('owner') or {}).get('handle') or item['author'],
                description=s.get('summary') or item['description'],
                skill_content=s.get('description') or s.get('overviewMd') or None,
                version=(data.get('latestVersion') or {}).get('version') or item['version'],
                created_at=utc(s.get('createdAt')), updated_at=utc(s.get('updatedAt')) or item['updated_at'],
                stars_scope='平台条目', comment_count=stats.get('comments'))
    for field in ('installs', 'downloads', 'stars', 'favorites', 'rating'):
        if stats.get(field) is not None:
            item[field] = stats[field]
    item['rating_count'] = stats.get('ratingCount')
    for url in (s.get('sourceUrl'), s.get('upstream_url')):
        if url and url.startswith('https://github.com/'):
            item['github_url'] = url
    if item['comment_count'] == 0:
        item.update(comments=[], comments_status='empty')


def claw_details(item, limit):
    data = api('https://clawhub.ai/api/v1/skills/' + component(item['name']))
    owner = (data.get('owner') or {}).get('handle')
    if not owner or owner != item.get('owner') or data['skill']['slug'] != item['name']:
        raise ValueError('ClawHub 作者或条目不匹配')
    marketplace(item, data)
    if item['comment_count']:
        item['warnings'].append('仅取得评论数，无正文')


def sample_comments(item, endpoint, limit):
    # 评论端点的一级评论总数可能与详情页缓存不同。
    samples, seen, totals = [], set(), []
    for order in ('hot', 'new'):
        try:
            page = api(endpoint + '&' + urlencode(dict(sort=order, limit=limit)))
            batch = page['items']
            totals.append(int(page['total']))
            samples.append([dict(id=c['id'], text=c['content'], likes=c.get('likeCount'),
                                 date=utc(c.get('createdAt')), order=order) for c in batch])
        except ERRORS as exc:
            item['warnings'].append(order + ' 评论读取失败 ' + str(exc)[:120])
    if not samples:
        item.update(comments=None, comments_status='failed')
        return
    count = totals[-1]
    if item.get('comment_count') not in (None, count):
        item['listing_comment_count'] = item['comment_count']
        item['warnings'].append('详情与一级评论数不同，分别保留')
    selected = []
    for i in range(limit):
        for batch in samples:
            if i < len(batch) and batch[i]['id'] not in seen and len(selected) < limit:
                selected.append(batch[i])
                seen.add(batch[i]['id'])
    status = 'sampled' if selected else ('empty' if not count else 'unavailable')
    item.update(comment_count=count, comments=selected, comments_status=status)


def tencent_details(item, limit):
    parts = item['id'].lstrip('@').split('/')
    slug = component(parts[-1])
    namespace = parts[0] if len(parts) == 2 else ''
    endpoint = 'https://api.skillhub.cn/api/v1/skills/' + slug
    params = '?' + urlencode(dict(namespace=namespace))
    data = api(endpoint + params)
    actual = (data.get('namespace') or {}).get('canonicalName')
    if (namespace and actual != item['id']) or data['skill']['slug'] != parts[-1]:
        raise ValueError('腾讯 SkillHub 命名空间或条目不匹配')
    marketplace(item, data)
    item['publisher'] = (data.get('publisher') or {}).get('name')
    if namespace:
        sample_comments(item, endpoint + '/comments' + params, limit)
    else:
        item['warnings'].append('未指定命名空间，跳过评论以防同名混淆')


@dataclass(frozen=True)
class Finder:
    search: Callable
    getDetails: Callable


FINDERS = {'skills.sh': Finder(skills_sh, page_details), 'github': Finder(github, gh_details),
           'skillhub': Finder(skillhub, tencent_details), 'clawhub': Finder(clawhub, claw_details)}



def collect(jobs, limit):
    groups, coverage = {}, []
    for source, query in dict.fromkeys(jobs):
        check = dict(source=source, query=query, checked_at=datetime.now(timezone.utc).isoformat())
        coverage.append(check)
        try:
            rows, warnings = FINDERS[source].search(query, limit)
            if not isinstance(rows, list) or any(not isinstance(r.get('id'), str) or not r['id'] for r in rows):
                raise ValueError('无法识别候选身份')
            rows = [normalized(source, r, check['checked_at']) for r in rows[:limit]]
        except ERRORS as exc:
            check.update(status='failed', error=str(exc)[:240])
            continue
        check.update(status='ok' if rows else 'empty', returned=len(rows), warnings=warnings)
        for row in rows:
            key = (source, row['id'])
            candidate = groups.setdefault(key, row)
            if query not in candidate['queries']:
                candidate['queries'].append(query)
    return dict(limit=limit, coverage=coverage, candidates=list(groups.values()))


def enrich(items, limit):
    for item in items:
        item['detail_at'] = datetime.now(timezone.utc).isoformat()
        try:
            FINDERS[item['source']].getDetails(item, limit)
            item['detail_status'] = 'ok'
        except ERRORS as exc:
            item['detail_status'] = 'failed'
            item['warnings'].append(str(exc)[:200])
    return items


def merge(items):
    # 仅折叠同仓库且可核实路径和正文的条目，保留每个平台的独立记录。
    groups = {}
    for item in items:
        key = (item['source'], item['id'])
        if item.get('declared_name') and item.get('path') and item.get('github_url'):
            key = (item['github_url'].lower(), item['path'])
        elif item.get('github_url') and item.get('skill_content'):
            matches = [x for x in items if x.get('declared_name') == item['name']
                       and x.get('path') and x.get('github_url') and x['github_url'].lower() == item['github_url'].lower()
                       and x['path'].split('/')[-2:] == [item['name'], 'SKILL.md']
                       and x.get('skill_content') and same_intro(x['skill_content'], item['skill_content'])]
            if len(matches) == 1:
                key = (matches[0]['github_url'].lower(), matches[0]['path'])
        groups.setdefault(key, []).append(item)
    return list(groups.values())


def same_intro(markdown, preview):
    def clean(s):
        return re.sub(r'\W+', '', s).casefold()
    intro = clean(preview)
    return len(intro) >= 120 and intro[:120] in clean(markdown)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('jobs', nargs='*', help='渠道=关键词，支持 ' + ', '.join(FINDERS))
    p.add_argument('--limit', type=int, default=10)
    p.add_argument('--details', type=Path, help='读取上一步搜索结果')
    p.add_argument('--pick', type=int, nargs='+', help='选取候选编号，从 1 开始')
    p.add_argument('--comments', type=int, default=20)
    a = p.parse_args()
    if not 1 <= a.limit <= 50 or not 1 <= a.comments <= 20:
        p.error('查询条数 1–50，评论样本 1–20')
    jobs, items = [], []
    if a.details:
        if a.jobs or not a.pick:
            p.error('详情模式只处理 --pick 指定的编号')
        rows = json.loads(a.details.read_text(encoding='utf-8'))['candidates']
        if not all(1 <= n <= len(rows) for n in a.pick):
            p.error('候选编号越界')
        items = [rows[n-1] for n in dict.fromkeys(a.pick)]
    else:
        if a.pick or not a.jobs:
            p.error('提供渠道=关键词或 --details 文件 --pick 编号')
        for job in a.jobs:
            source, _, query = job.partition('=')
            if source not in FINDERS or not query.strip():
                p.error('无效渠道或空查询 ' + job)
            jobs.append((source, query.strip()))
    if any(s == 'github' for s, _ in jobs) or any(i['source'] == 'github' for i in items):
        try:
            run('gh', 'api', 'user')
        except ERRORS as exc:
            def unavailable(*_, reason=str(exc)):
                raise ValueError('gh api user 失败 ' + reason)
            FINDERS['github'] = Finder(unavailable, unavailable)
    if items:
        result = dict(groups=merge(enrich(items, a.comments)))
        failed = all(i['detail_status'] == 'failed' for i in items)
    else:
        result = collect(jobs, a.limit)
        for n, item in enumerate(result['candidates'], 1):
            item['number'] = n
        failed = all(c['status'] == 'failed' for c in result['coverage'])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(failed)


if __name__ == '__main__':
    sys.exit(main())
