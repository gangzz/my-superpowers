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
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlencode


def output(*args):
    # 这里只执行只读查询。限流、权限、输入错误不重放。
    for attempt in range(3):
        try:
            result = subprocess.run(args, capture_output=True, text=True, timeout=25)
        except subprocess.TimeoutExpired:
            if attempt == 2:
                raise
        else:
            if not result.returncode:
                return result.stdout
            error = result.stderr.strip()[:220] or f'{args[0]} exit {result.returncode}'
            transient = (args[0] == 'curl' and result.returncode in (6, 7, 18, 28, 35, 52, 56)) or re.search(
                r'handshake timeout|connection reset|timed out|i/o timeout|(?:HTTP |error: )(?:502|503|504)\b',
                error, re.I)
            if not transient or attempt == 2:
                raise ValueError(error)
        time.sleep(2 ** attempt)


def run(*args):
    return json.loads(output(*args))


def get(url, query, limit):
    return run('curl', '-fsS', '--max-time', '20', url + '?' + urlencode(dict(q=query, limit=limit)))


def skills_sh(query, limit):
    warnings = []
    try:
        data = get('https://www.skills.sh/api/search', query, limit)
    except ERRORS as exc:
        warnings.append('主域查询失败，改用备用域名 ' + str(exc)[:120])
        data = get('https://skills.sh/api/search', query, limit)
    return [dict(id=s['id'], name=s['skillId'], url='https://skills.sh/' + quote(s['id']),
                 source_hint=s['source'], installs=s.get('installs')) for s in data['skills']], warnings


class SearchWarnings(list):
    """保留原有告警数组，单独标记结果是否完整，避免按提示文案推断。"""
    partial = False


def github_tree(repo, terms, limit):
    # 只对明确指定的公开仓库补查。目录名匹配是线索，不能代替正文搜索。
    meta = run('gh', 'api', 'repos/' + repo)
    if meta.get('private') is not False or meta['full_name'].lower() != repo.lower():
        raise ValueError('无法确认公开仓库身份')
    tree = run('gh', 'api', 'repos/' + repo + '/git/trees/HEAD?recursive=1')
    rows = []
    for node in tree['tree']:
        path = node['path']
        if node['type'] != 'blob' or path.split('/')[-1] != 'SKILL.md':
            continue
        if not all(term in path.casefold() for term in terms):
            continue
        rows.append(dict(path=path, repository=meta, matched_by='tree_path',
                         html_url=f"https://github.com/{repo}/blob/{tree['sha']}/{quote(path)}"))
        if len(rows) == limit:
            break
    return rows, tree.get('truncated', False)


def github(query, limit):
    match = re.search(r'(?:^|\s)repo:([\w.-]+/[\w.-]+)(?=\s|$)', query)
    terms = []
    if match and '..' not in match[1]:
        rest = (query[:match.start()] + ' ' + query[match.end():]).strip()
        if all(re.fullmatch(r'(?:path:)?[\w./-]+', t.strip('"')) for t in rest.split()):
            terms = [t.strip('"').split(':')[-1].casefold() for t in rest.split()]
    try:
        data = run('gh', 'api', '-X', 'GET', 'search/code', '-f', 'q=' + query + ' filename:SKILL.md',
                   '-F', f'per_page={limit}')
    except ERRORS as exc:
        if not terms:
            raise
        data = dict(items=[], incomplete_results=True, reason=str(exc)[:120])
    hits = data['items']
    if not isinstance(hits, list):
        raise ValueError('GitHub 搜索结果格式异常')
    warnings = SearchWarnings()
    if data.get('incomplete_results'):
        warnings.partial = True
        warnings.append(('GitHub 返回不完整结果 ' + data.get('reason', '')).strip())
    if terms and (not hits or data.get('incomplete_results')):
        try:
            extra, truncated = github_tree(match[1], terms, limit)
            if extra:
                warnings.append('按公开仓库路径补查，需复核正文')
                hits = extra + hits
            if truncated:
                warnings.partial = True
                warnings.append('仓库目录截断')
            elif all(k.startswith('path:') for k in rest.split()):
                # 路径限定可由完整目录回答。只检查目录无法证明正文没有命中。
                warnings.partial = False
            else:
                warnings.partial = True
                warnings.append('目录补查无法覆盖正文')
        except ERRORS as exc:
            warnings.partial = True
            warnings.append('目录补查失败 ' + str(exc)[:120])
    rows = {}
    for hit in hits:
        if hit['repository'].get('private') is not False:
            warnings.partial = True
            warnings.append('已跳过无法确认公开的条目')
            continue
        repo, path = hit['repository']['full_name'], hit['path']
        key = repo.lower() + '/' + path
        rows.setdefault(key, dict(id=key, name=path.split('/')[-2] if '/' in path else repo,
                                  repo=repo, path=path, url=hit['html_url'], github_url='https://github.com/' + repo,
                                  matched_by=hit.get('matched_by', 'code'), author=repo.split('/')[0]))
    if terms and data.get('incomplete_results') and not all(k.startswith('path:') for k in rest.split()):
        warnings.append('目录补查无法覆盖正文，结果可能截断')
    return list(rows.values())[:limit], warnings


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
        url = s.get('canonicalUrl') or (s.get('links') or {}).get('canonical')
        key = s.get('id') or ((owner + '/') if owner else '') + s['slug']
        origin = s.get('source') or ('skills-sh' if key.startswith('skills-sh:') else 'clawhub')
        row = dict(id=key, name=s['slug'], owner=owner, summary=s.get('summary'), origin=origin,
                   url='https://clawhub.ai' + url if url and url.startswith('/') else url,
                   updated_at_ms=s.get('updatedAt'))
        if origin == 'skills-sh':
            # 镜像的 downloads 可能实际来自 skills.sh 安装量，不能计为下载。
            identity = s.get('sourceIdentity') or {}
            row.update(installs=identity.get('lifetimeInstalls'), listing_id=identity.get('id'),
                       installs_scope='skills.sh 累计安装')
        elif origin == 'clawhub':
            stats = ((s.get('native') or {}).get('skill') or {}).get('stats') or {}
            metrics = s.get('metrics') or {}
            row.update(installs=stats.get('installs'), stars=stats.get('stars'), stars_scope='平台条目',
                       downloads=stats.get('downloads', s.get('downloads')), comment_count=stats.get('comments'),
                       favorites=metrics.get('bookmarks'), installs_60d=metrics.get('rolling60DayInstalls'))
        rows.append(row)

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


def public_source(item, limit):
    """仅用于已指明仓库的条目。两域名可能重定向至同一主机。"""
    repo = item.get('source_hint') or ''
    key = item.get('listing_id') or item['id']
    if (not re.fullmatch(r'[\w.-]+/[\w.-]+', repo) or '..' in repo
            or key.casefold() != (repo + '/' + item['name']).casefold()):
        raise ValueError('无法核实 skills.sh 仓库线索')
    error = check_github()
    if error:
        raise ValueError(error)
    hits, truncated = github_tree(repo, [item['name'].casefold()], None)
    paths = [h['path'] for h in hits if h['path'].split('/')[-2:] == [item['name'], 'SKILL.md']]
    if truncated or len(paths) != 1:
        raise ValueError('公开目录未找到唯一同名 Skill')
    record = dict(repo=repo, path=paths[0])
    gh_details(record, limit)
    if record['declared_name'] != item['name']:
        raise ValueError('仓库声明名称与目录条目不一致')
    item.update(record)
    item['warnings'].append('已从同名公开仓库文件补查，平台版本一致性未验证')


def page_details(item, limit):
    key = '/'.join(component(part) for part in (item.get('listing_id') or item['id']).split('/'))
    try:
        page = output('curl', '-fsSL', '--max-time', '18', 'https://www.skills.sh/' + key)
    except ERRORS as exc:
        item['warnings'].append('详情页改用备用域名 ' + str(exc)[:120])
        try:
            page = output('curl', '-fsSL', '--max-time', '18', 'https://skills.sh/' + key)
        except ERRORS as backup:
            item['warnings'].append('备用域名读取失败 ' + str(backup)[:120])
            return public_source(item, limit)
    prose = re.search(r'<div class="prose [^>]*>(.*?)</div>', page, re.S)
    content = html.unescape(re.sub('<[^>]+>', '', prose[1])).strip() if prose else ''
    if not content:
        raise ValueError('未找到平台公开说明')
    item.update(skill_content=content, description=content[:450], content_scope='平台预览')
    hint = item.get('source_hint') or ''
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
    if '..' in path.split('/') or path.split('/')[-1] != 'SKILL.md':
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
    item.update(content_scope='SKILL.md', skill_content=body, declared_name=name[1].strip(' "\'') if name else None,
                description=summary[1] if summary and summary[1].strip() not in ('>','>-','|','|-') else body[:450], content_url=file['html_url'])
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
                skill_content=s.get('description') or s.get('overviewMd') or None, content_scope='平台说明',
                version=(data.get('latestVersion') or {}).get('version') or item['version'],
                created_at=utc(s.get('createdAt')), updated_at=utc(s.get('updatedAt')) or item['updated_at'],
                stars_scope='平台条目', comment_count=stats.get('comments', item.get('comment_count')))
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
    if item.get('origin') == 'skills-sh' or item.get('id','').startswith('skills-sh:'):
        key = item['id'].partition(':')[2]
        if (not key or item.get('listing_id') not in (None, key) or key.split('/')[-1] != item['name']
                or (item.get('owner') and key.split('/')[0].lower() != item['owner'].lower())):
            raise ValueError('skills.sh 镜像身份不一致')
        item.update(listing_id=key, source_hint=key.rsplit('/', 1)[0], downloads=None,
                    content_url='https://skills.sh/' + quote(key))
        return page_details(item, limit)
    if item.get('origin', 'clawhub') != 'clawhub':
        raise ValueError('未支持的镜像来源')
    data = api('https://clawhub.ai/api/v1/skills/' + component(item['name']))
    owner = (data.get('owner') or {}).get('handle')
    if not owner or owner != item.get('owner') or data['skill']['slug'] != item['name']:
        raise ValueError('ClawHub 作者或条目不匹配')
    marketplace(item, data)
    if not (item['skill_content'] or '').strip():
        read_file(item, 'https://clawhub.ai/api/v1/skills/' + component(item['name']) + '/file?path=SKILL.md')
    if item['comment_count']:
        item['warnings'].append('仅取得评论数，无评论正文')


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
    if len(samples) < 2 or (count and not selected):
        status = 'partial'
    item.update(comment_count=count, comments=selected, comments_status=status)


def read_file(item, url):
    try:
        body = output('curl', '-fsSL', '--max-time', '18', url)
        if not re.match(r'^---\s*\n.*?\n---(?:\s|$)', body.lstrip('\ufeff'), re.S):
            raise ValueError('响应缺少 SKILL.md 文件头')
        item.update(skill_content=body, content_url=url, content_scope='SKILL.md')
    except ERRORS as exc:
        item['warnings'].append('正文补查失败 ' + str(exc)[:140])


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
        if not (item.get('skill_content') or '').strip():
            read_file(item, endpoint + '/file' + params + '&path=SKILL.md')
        sample_comments(item, endpoint + '/comments' + params, limit)
    else:
        item['warnings'].append('未指定命名空间，跳过评论以防同名混淆')


@dataclass(frozen=True)
class Finder:
    search: Callable
    getDetails: Callable


FINDERS = {'skills.sh': Finder(skills_sh, page_details), 'github': Finder(github, gh_details),
           'skillhub': Finder(skillhub, tencent_details), 'clawhub': Finder(clawhub, claw_details)}



def collect(jobs, limit, github_error=None):
    groups, coverage = {}, []
    for source, query in dict.fromkeys(jobs):
        check = dict(source=source, query=query, checked_at=datetime.now(timezone.utc).isoformat())
        coverage.append(check)
        try:
            if source == 'github' and github_error:
                raise ValueError(github_error)
            rows, warnings = FINDERS[source].search(query, limit)
            if not isinstance(rows, list) or any(not isinstance(r.get('id'), str) or not r['id'] for r in rows):
                raise ValueError('无法识别候选身份')
            rows = [normalized(source, r, check['checked_at']) for r in rows[:limit]]
        except ERRORS as exc:
            check.update(status='failed', error=str(exc)[:240])
            continue
        status = 'ok' if rows else 'empty'
        if getattr(warnings, 'partial', False):
            status = 'partial'
        check.update(status=status, returned=len(rows), warnings=warnings)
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
            if not (item.get('skill_content') or '').strip() or item.get('comments_status') in ('failed', 'partial'):
                item['detail_status'] = 'partial'
                item['warnings'].append('正文或评论未完整取得')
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


def check_github():
    try:
        run('gh', 'api', 'user')
    except ERRORS as exc:
        return 'gh api user 失败 ' + str(exc)


def repository_facts(items, auth_error):
    # 平台收藏和仓库 Stars 分开。每个仓库只补查一次。
    cache = {}
    for i in items:
        url = i.get('github_url') or ''
        match = re.match(r'^https://github\.com/([\w.-]+/[\w.-]+)(?:/|$)', url)
        if not match or '..' in match[1]:
            continue
        repo = match[1]
        if i.get('stars_scope') == 'GitHub 仓库' and i.get('stars') is not None:
            i.update(github_stars=i['stars'], repo_status='ok')
            continue
        if repo.lower() not in cache:
            try:
                if auth_error:
                    raise ValueError(auth_error)
                info = run('gh', 'api', 'repos/' + repo)
                if info.get('private') is not False or info['full_name'].lower() != repo.lower():
                    raise ValueError('仓库身份不匹配')
                cache[repo.lower()] = (info['stargazers_count'], None)
            except ERRORS as exc:
                cache[repo.lower()] = (None, str(exc)[:140])
        stars, error = cache[repo.lower()]
        if error:
            i['github_stars'] = None
            i['repo_status'] = 'failed'
            i['warnings'].append('仓库星数未取得 ' + error)
            if i['detail_status'] == 'ok':
                i['detail_status'] = 'partial'
        else:
            i.update(github_stars=stars, repo_status='ok')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('jobs', nargs='*', help='渠道=关键词，支持 ' + ', '.join(FINDERS))
    p.add_argument('--require-all', action='store_true', help='完整搜索必须覆盖所有 Finder')
    p.add_argument('--limit', type=int, default=10)
    p.add_argument('--details', type=Path, help='读取上一步搜索结果')
    p.add_argument('--pick', type=int, nargs='+', help='选取候选编号，从 1 开始')
    p.add_argument('--comments', type=int, default=20)
    a = p.parse_args()
    if not 1 <= a.limit <= 50 or not 1 <= a.comments <= 20:
        p.error('查询条数 1–50，评论样本 1–20')
    jobs, items = [], []
    if a.details:
        if a.jobs or not a.pick or a.require_all:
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
    needs_gh = any(s == 'github' for s, _ in jobs) or any(i['source'] == 'github' for i in items)
    auth_error = check_github() if needs_gh else None
    if a.details:
        result = dict(coverage=[])
        for i in items:
            i['warnings'] = []
            for field in ('detail_status', 'detail_at', 'repo_status', 'github_stars', 'skill_content', 'comments'):
                i.pop(field, None)
            i.update(skill_content=None, comments=None, comments_status='unavailable')
    else:
        # gh 未授权时保留其他来源，不能让未验证账号继续查询。
        result = collect(jobs, a.limit, auth_error)
        items = result['candidates']
        for n, item in enumerate(items, 1):
            item['number'] = n
    if auth_error:
        for item in items:
            if item['source'] == 'github':
                item.update(detail_status='failed')
                item['warnings'].append(auth_error)
    enrich([i for i in items if not (auth_error and i['source'] == 'github')], a.comments)
    if not needs_gh and any(i.get('github_url') for i in items):
        auth_error = check_github()
    repository_facts(items, auth_error)
    if a.details:
        result['groups'] = merge(items)
    else:
        result['group_numbers'] = [[i['number'] for i in group] for group in merge(items)]
    problems = [c for c in result['coverage'] if c['status'] in ('failed','partial')]
    incomplete = [i for i in items if i['detail_status'] != 'ok']
    missing = sorted(set(FINDERS) - {s for s, _ in jobs}) if not a.details else []
    result['stage'] = 'collection'
    result['ready_for_delivery'] = False
    result['summary'] = dict(queries_incomplete=len(problems), candidates=len(items),
                             missing_finders=missing, details_incomplete=len(incomplete),
                             complete=not (problems or incomplete or (a.require_all and missing)))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(not result['summary']['complete'])


if __name__ == '__main__':
    sys.exit(main())
