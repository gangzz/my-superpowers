"""核对完整搜索批次和逐项评价。模型负责判断，脚本不调用网络、不打分。"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

if __package__:
    from .discover import FINDERS
else:
    from discover import FINDERS


FIELDS = ('fit', 'effect', 'adoption', 'maintenance', 'feedback', 'requirements', 'next_test')
VERDICTS = ('试用', '拆解', '观察', '不推荐')


def key(row):
    values = row['source'], row['id']
    if not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError('缺少平台或候选 ID')
    return values


def text(value):
    return isinstance(value, str) and value.strip() not in ('', '-', '...', 'TODO', '待填')


def prepare(batches):
    if not batches:
        raise ValueError('缺少搜索批次')
    candidates, sources, problems = {}, set(), []
    for n, batch in enumerate(batches, 1):
        rows = batch['candidates']
        if not batch['coverage'] or not isinstance(rows, list):
            raise ValueError('需要原始搜索结果，不能只提交补查记录')
        summary = batch['summary']
        if summary['candidates'] != len(rows):
            raise ValueError('候选数量与采集摘要不一致')
        if summary.get('complete') is not True:
            problems.append(f'批次 {n} 采集不完整')
        for query in batch['coverage']:
            sources.add(query['source'])
            if query['status'] not in ('ok', 'empty'):
                problems.append(f"批次 {n} {query['source']} 查询未完成")
        for row in rows:
            identity = key(row)
            if row.get('detail_status') != 'ok' or not text(row.get('skill_content')):
                problems.append(f'{identity} 缺少完整详情')
            candidates[identity] = row
    missing = set(FINDERS) - sources
    if missing:
        problems.append('漏查渠道 ' + ', '.join(sorted(missing)))
    if not candidates:
        problems.append('没有候选可评价')
    digest = hashlib.sha256(json.dumps(batches, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return candidates, digest, problems


def template(data):
    candidates, digest, _ = data
    return dict(batch_sha256=digest, goal='', case='', reviews=[
        dict(source=s, id=i, decision='', reason='', evidence='', analysis={})
        for s, i in candidates])


def check(data, report):
    candidates, digest, problems = data
    issues = list(problems)
    if report.get('batch_sha256') != digest:
        issues.append('评价与本次搜索批次不匹配')
    if not text(report.get('goal')) or not text(report.get('case')):
        issues.append('缺少目标或共同试题')
    seen, counts = set(), Counter()
    for row in report['reviews']:
        identity = key(row)
        if identity in seen or identity not in candidates:
            issues.append(f'{identity} 重复或不在本批次')
            continue
        seen.add(identity)
        decision = row.get('decision')
        if decision not in ('深评', '排除', '待补证') or not text(row.get('reason')):
            issues.append(f'{identity} 缺少有效去向或理由')
            continue
        counts[decision] += 1
        if decision == '待补证':
            issues.append(f'{identity} 待补证')
        elif not text(row.get('evidence')):
            issues.append(f'{identity} 缺少可回查依据')
        if decision == '深评':
            analysis = row.get('analysis') or {}
            missing = [k for k in FIELDS if not text(analysis.get(k))]
            if analysis.get('verdict') not in VERDICTS:
                missing.append('verdict')
            if missing:
                issues.append(f"{identity} 深评缺少 {', '.join(missing)}")
        elif row.get('analysis'):
            issues.append(f'{identity} 未进入深评却附有深评结论')
    for identity in sorted(set(candidates) - seen):
        issues.append(f'{identity} 漏评')
    return dict(ready_for_delivery=not issues, candidates=len(candidates),
                decisions=dict(counts), issues=issues)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('search', type=Path, nargs='+', help='全部原始搜索 JSON，顺序固定')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--init', action='store_true', help='输出空白评价表')
    mode.add_argument('--check', type=Path, help='核对已经填写的评价表')
    args = parser.parse_args()
    try:
        data = prepare([json.loads(p.read_text(encoding='utf-8')) for p in args.search])
        result = template(data) if args.init else check(data, json.loads(args.check.read_text(encoding='utf-8')))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        result = dict(ready_for_delivery=False, issues=[f'输入无效 {exc}'])
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(not result.get('ready_for_delivery', args.init))


if __name__ == '__main__':
    raise SystemExit(main())
