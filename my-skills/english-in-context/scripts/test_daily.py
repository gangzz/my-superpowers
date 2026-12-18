import json, os, sqlite3, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import daily as d
from contextlib import closing

class Daily(unittest.TestCase):
 def test_sources(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp)
   (root/'sessions').mkdir()
   (root/'archived_sessions').mkdir()
   day=d.date(2026,1,2); a,b=d.day_bounds(day)
   with closing(sqlite3.connect(root/'state_5.sqlite')) as db,db:
    db.execute('create table threads(id,thread_source,source)')
    db.executemany('insert into threads values(?,?,?)',[('a','user','desktop'),('b','guardian_review','subagent'),('c','automation','desktop')])
   with closing(sqlite3.connect(root/'thread_history_1.sqlite')) as db,db:
    db.execute('create table thread_items(thread_id,created_at_ms,item_type,item_json)')
    for t,ms,msg in [('a',a,'How to say 复习?'),('b',a,'agent'),('c',a,'auto'),('a',b,'today'),('a',a-1,'before')]:
     db.execute("insert into thread_items values(?,?,'userMessage',?)",(t,ms,json.dumps(dict(content=[dict(type='text',text=msg)]))))
   for t in ('a','older'):
    msg='How to say 复习?' if t=='a' else '昨天的句子'
    path=root/'archived_sessions'/(t+'.jsonl')
    path.write_text(json.dumps(dict(payload=dict(id=t)))+'\n'+json.dumps(dict(timestamp='2026-01-01T16:00:00Z',type='event_msg',payload=dict(type='user_message',message=msg)))+'\n')
   e,s=d.scan(day,'owner',root)
   self.assertEqual(s['threads'],2)
   self.assertEqual(sorted(x[2] for x in e.values()),['How to say 复习?','昨天的句子'])
   self.assertEqual(d.personal('Workspace ID：a\n发送者：guest\n消息：other','owner'),'')
   self.assertEqual(d.personal('Workspace ID：a\n发送者：owner\n消息：test\n请在当前工作目录内完成','owner'),'test')
   self.assertNotIn('abc123',d.personal('password=abc123','owner'))
 def test_receipt(self):
  x=dict(ref='a',content='review',meaning='复习',type='word',example='We review the lesson.')
  ev={'a':('t',0,'复习怎么说？'),'b':('t',0,'不要记录，别记')}
  with tempfile.TemporaryDirectory() as tmp,patch.object(d,'local_word',return_value=None):
   calls=[]
   def mock(obj,path,action):
    self.assertNotIn('ref',obj);calls.append(action)
   def submit(rows):return d.submit(rows,ev,Path(__file__),Path(tmp)/'log.sqlite3',True,mock)
   ev['1234567890abcdef00']=ev['a']
   self.assertNotIn('ref',d.prepare(dict(x,ref='1234567890abcdef00'),ev))
   with self.assertRaises(ValueError):d.prepare(dict(x,translation='电话12345678'),ev)
   self.assertEqual(submit([x]),{'confirmed':1})
   self.assertEqual(submit([x]),{'repeat':1})
   self.assertEqual(calls,['check','send'])
   for item in [dict(x,ref='b'),dict(x,ref='x'),dict(x,example='https://example.com'),dict(x,target='bad'),dict(x,unknown='value')]:
    with self.assertRaises(ValueError):submit([item])
   def fail(obj,path,mode):
    if mode=='send':raise ValueError("simulated connection loss")
   other=dict(x,meaning="审阅")
   with self.assertRaises(ValueError):
    d.submit([other],ev,Path(__file__),Path(tmp)/'log.sqlite3',True,fail)
   self.assertEqual(submit([other]),{'confirmed':1})
   with patch.object(d,'local_word',return_value=('known',)):
    self.assertEqual(submit([x]),{'known':1})
if __name__=='__main__': unittest.main()
