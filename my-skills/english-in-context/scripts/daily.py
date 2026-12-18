"""Explicit previous-day review. Local evidence, separate opt-in delivery."""
from contextlib import closing
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import argparse, collections, hashlib, json, os, re, sqlite3, subprocess, sys

TZ = ZoneInfo("Asia/Shanghai")
ROOT = Path(os.getenv("CODEX_HOME") or Path.home()/".codex")
WORDS = Path.home()/".local/share/english-in-context/words.sqlite3"
AUTO = {"guardian_review", "automation", "subagent", "memory_consolidation"}
EXCLUDE = ("<environment_context>", "# AGENTS.md instructions", "<codex_internal_context",
           "<turn_aborted>", "<codex_delegation>", "<subagent_notification>",
           "<permissions instructions>", "<user_instructions>", "<skill>", "<automation",
           "Automation ID:", "Automation memory:", "<collaboration_mode>")
PRIVATE = re.compile(r"(?i)https?://|www\.|@|(?:cli|ou|oc|sk)_[\w-]+|bearer\s|[0-9]{6}|[a-z0-9_-]{28,}|(?:secret|token|password|密钥|密码)\s*[:=：]|[/\\](?:Users|home|Volumes|private|tmp)[/\\]")
REFUSE = re.compile(r"别记|不记录|不要记|不收录|不要收录|不要上传|不上传|别上传|不要同步|别同步|别收录|只谈工作|暂停辅导|不要保存|do(?:n't| not) (?:save|record|upload|sync|add)|off the record", re.I)

def ro(path):
    return sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True, timeout=10)

def digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()

def day_bounds(day):
    a = datetime.combine(day, time.min, TZ)
    return int(a.timestamp()*1000), int((a+timedelta(days=1)).timestamp()*1000)

def content(item):
    return "\n".join(p["text"] for p in item.get("content",[]) if isinstance(p,dict)
                     and p.get("type") in ("text","input_text") and isinstance(p.get("text"),str))

def personal(raw, sender):
    text = raw.strip()
    if not text or text.startswith(EXCLUDE):
        return ""
    if text.startswith("Workspace ID"):
        name = re.search(r"(?m)^发送者[：:]\s*([^\n]+)",text)
        if not sender or not name or name[1].strip()!=sender:
            return ""
        message = re.split(r"(?m)^消息[：:]",text,maxsplit=1)
        if len(message)!=2:
            return ""
        text = re.split(r"\n(?:请在当前工作目录|请直接用自然语言回复|请在当前工作区|回复会显示在飞书)",message[1])[0]
    if "# Files mentioned by the user:" in text:
        text = text.partition("## My request:")[2]
    text = re.sub(r"\[图片[:：][^\]]+\]", "", text)
    text = re.split(r"(?m)^附件文件本地路径|^<environment_context>", text)[0]
    text = re.sub(r"(?s)```.*?(?:```|$)|<[^>]+>.*?</[^>]+>|\[\$[^\]]+\]\([^)]*\)", " ",text)
    text = re.sub(r"(?m)^\s*(?:>|#{1,6}\s|\[?image attachment).*"," ",text,flags=re.I)
    text = re.sub(r"(?i)https?://\S+|(?:/[^\s/]+){2,}|\S+@\S+|\S{65,}[a-zA-Z0-9_-]{12,}"," [… ] ",text)
    text = re.sub(r"(?i)(?:[a-z0-9_]+@\S+|(?:bearer|api[_-]?key|password|secret|token|密码|密钥)\s*[:=：]?\s+\S+|(?:cli|ou|oc|sk)_[\w-]+|[a-z0-9_-]{28,}|[0-9]{6,})", "[…]", text)
    text = " ".join(line for line in text.splitlines() if not PRIVATE.search(line))
    return " ".join(text.split())

def scan(day, sender, root=ROOT):
    lo,hi = day_bounds(day)
    state = ro(root/"state_5.sqlite")
    threads = {t:(kind,src) for t,kind,src in state.execute("SELECT id,thread_source,source FROM threads")}
    state.close()
    hist = ro(root/"thread_history_1.sqlite")
    results, files, failures = {}, 0, 0
    def add(t,ms,msg):
        kind,source=threads.get(t,(None,""))
        if not t or kind in AUTO or "subagent" in str(source) or not lo<=ms<hi:
            return
        cleaned = personal(msg,sender)
        if not cleaned:
            return
        ref=digest(day.isoformat(),t,cleaned)[:18]
        results.setdefault(ref, (t,ms,cleaned))
    for tid,stamp,raw in hist.execute("SELECT thread_id,created_at_ms,item_json FROM thread_items WHERE item_type='userMessage' AND created_at_ms>=? AND created_at_ms<?",(lo,hi)):
        add(tid,stamp,content(json.loads(raw)))
    hist.close()
    # Rollouts may have moved, split, or been archived since the turn.
    if not (root/"sessions").is_dir():
        raise ValueError("本机会话目录不可读")
    for directory in [root/"sessions",root/"archived_sessions"]:
        if not directory.exists():continue
        for path in directory.rglob("*.jsonl"):
            try:
                if path.is_symlink() or path.stat().st_mtime*1000<lo:continue
                with path.open("rb") as stream:
                    meta = json.loads(next(stream))["payload"]
                    tid=meta.get("id")
                    kind,src=threads.get(tid,(None,meta.get("source","")))
                    if kind in AUTO or "subagent" in str(src) or not tid:continue
                    files+=1
                    modern, legacy=[],[]
                    for line in stream:
                        head=line[:600]
                        if not any(k in head for k in (b'"UserMessage"',b'"user_message"',b'"userMessage"',b'"user"')):continue
                        row=json.loads(line)
                        payload=row.get("payload",{})
                        stamp=int(datetime.fromisoformat(row['timestamp'].replace('Z','+00:00')).timestamp()*1000)
                        if not lo<=stamp<hi:continue
                        item=payload.get("item",{})
                        if row.get("type")=="event_msg":
                            if payload.get("type")=="user_message":
                                modern.append((stamp,payload.get("message","")))
                            elif payload.get("type")=="item_completed" and item.get("type") in ("UserMessage","userMessage"):
                                modern.append((stamp,content(item)))
                        elif row.get("type")=="response_item" and payload.get("role")=="user":
                            legacy.append((stamp,content(payload)))
                    for stamp,text in modern or legacy:add(tid,stamp,text)
            except (OSError,ValueError,KeyError,StopIteration,TypeError):
                failures+=1
    ordered=dict(sorted(results.items(),key=lambda pair:pair[1][1]))
    stats=dict(date=day.isoformat(),threads=len({v[0] for v in ordered.values()}),messages=len(ordered),
               rollout_files=files,unreadable=failures)
    return ordered,stats

def local_word(word):
    if not WORDS.exists():return None
    db=ro(WORDS)
    row=db.execute("SELECT state FROM words WHERE word=? COLLATE NOCASE",(word,)).fetchone()
    db.close()
    return row

def prepare(x, evidence):
    if not isinstance(x,dict) or set(x)-{"ref","content","meaning","type","example","target","translation","phonetic"}:
        raise ValueError("只接受规定的学习字段")
    if not all(isinstance(v,str) for v in x.values()):raise ValueError("字段必须为文本")
    x={k:" ".join(v.split()) for k,v in x.items()}
    ref=x.get('ref','')
    if ref not in evidence or REFUSE.search(evidence[ref][2]):raise ValueError("缺少本人有效来源或本人已拒绝")
    word=x.get('content','')
    meaning=x.get('meaning','')
    example=x.get('example','')
    target=x.get('target',word)
    trans=x.get('translation','')
    ipa=x.get('phonetic','')
    if not (re.fullmatch(r"[A-Za-z][A-Za-z .,'?!’–\-]{0,89}",word) and 1<=len(meaning)<=80 and
            re.fullmatch(r"[A-Za-z][a-zA-Z .,'’?!;:\-]{2,179}",example) and target and target in example and
            len(trans)<=120 and len(ipa)<=100 and x.get('type') in ('word','phrase','sentence')):
        raise ValueError("请核对英文表达、释义、例句、词形和类型")
    if any(PRIVATE.search(v) or re.search(r"[`<>{}\\]|\n",v) for k,v in x.items() if k!="ref"):
        raise ValueError("含有私密或非学习内容")
    if len(example)>20 and example.casefold() in evidence[ref][2].casefold():
        raise ValueError("请另写脱敏例句，不传原话")
    if not re.search(r"[一-龥]", meaning) or target not in example or not re.search(r"[a-zA-Z]",target):
        raise ValueError("需要中文释义和准确的目标词形")
    return dict(content=word,meaning=meaning,type=x['type'],phonetic=ipa,
                contexts=[dict(content=example,target_text=target,translation=trans,source='example')])

def deliver(obj,bridge,mode):
    proc=subprocess.run([sys.executable,"-B",str(bridge),"--json","--"+mode],
                        input=json.dumps(obj,ensure_ascii=False),text=True,capture_output=True,timeout=35)
    if proc.returncode!=0:raise ValueError("收录接口未确认，请检查绑定、网络和权限，原样重试")
    if ('未写入' if mode=='check' else '拾词已收录') not in proc.stdout:
        raise ValueError("无法确定收录结果")

def submit(rows, evidence, bridge, ledger, send=False, deliver_fn=deliver):
    if not isinstance(rows,list):raise ValueError("请传入数组")
    batch=[(x,prepare(x,evidence)) for x in rows]
    if len(batch)>60:raise ValueError("一次最多处理 60 条，分批核对")
    if not bridge.is_file():raise ValueError("收录工具不可用")
    if send and (ledger.is_symlink() or ledger.suffix!=".sqlite3" or ledger.resolve()==WORDS.resolve()):
        raise ValueError("请选择独立的本机摘要回执库")
    counts=collections.Counter()
    with closing(sqlite3.connect(ledger if send else ":memory:",timeout=45)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS receipts(k TEXT PRIMARY KEY,done INTEGER NOT NULL)")
        for x,obj in batch:
            key=digest(x['ref'],obj['content'].casefold(),obj['meaning'])
            existing=local_word(obj['content'])
            if existing and existing[0]=='known':
                counts['known']+=1
                continue
            db.execute("BEGIN IMMEDIATE")
            try:
                if db.execute("SELECT 1 FROM receipts WHERE k=?",(key,)).fetchone():
                    counts['repeat']+=1
                    continue
                deliver_fn(obj,bridge,"check")
                if send:deliver_fn(obj,bridge,"send")
                db.execute("INSERT INTO receipts VALUES(?,1)",(key,))
                counts['confirmed' if send else 'validated']+=1
            except BaseException:
                db.rollback()
                raise
            finally:
                if db.in_transaction:db.commit()
    return dict(counts)

def main():
    os.umask(0o077)
    p=argparse.ArgumentParser()
    p.add_argument("action",choices=("scan","check","send"))
    p.add_argument("--date",type=date.fromisoformat,default=datetime.now(TZ).date()-timedelta(days=1))
    p.add_argument("--sender",default="")
    p.add_argument("--bridge",type=Path)
    p.add_argument("--ledger",type=Path)
    p.add_argument("--page",type=int,default=1)
    p.add_argument("--size",type=int,default=25)
    args=p.parse_args()
    if args.date>=datetime.now(TZ).date():p.error("只处理已结束的自然日")
    if args.page<1 or not 1<=args.size<=100:p.error("页码或大小无效")
    evidence,stats=scan(args.date,args.sender)
    if args.action=="scan":
        # All user turns are inspected. Do not output long unrelated documents.
        texts=[]
        for ref,(thread,stamp,t) in evidence.items():
            for start in range(0,len(t),700):
                texts.append(dict(ref=ref,thread=digest(thread)[:8],time=datetime.fromtimestamp(stamp/1000,TZ).strftime('%H:%M'),
                                  offset=start,text=t[start:start+700]))
        start=(args.page-1)*args.size
        print(json.dumps(dict(**stats,page=args.page,pages=(len(texts)+args.size-1)//args.size),ensure_ascii=False))
        for row in texts[start:start+args.size]:print(json.dumps(row,ensure_ascii=False))
        return
    if not args.bridge or (args.action=='send' and not args.ledger):p.error("请指定收录工具与回执位置")
    if stats["unreadable"]:print("部分原始分片不可读，须报告覆盖缺口",file=sys.stderr)
    print(json.dumps(submit(json.load(sys.stdin),evidence,args.bridge,args.ledger,args.action=='send')))
if __name__=="__main__":
    try:main()
    except (ValueError,sqlite3.Error,OSError,subprocess.SubprocessError) as exc:
        sys.exit(str(exc) if type(exc) is ValueError else "本机操作未完成，请检查数据源与权限")
