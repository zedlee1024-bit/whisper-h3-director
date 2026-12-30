"""Offline regression checks using synthetic data. No canvas access or external processes."""
import json
import os
import runpy
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
P = runpy.run_path(str(ROOT/'scripts/plan.py'))
validate, decode, invalid = P['validate'], P['decode'], P['Invalid']


def fixture():
    return decode((ROOT/'references/example.json').read_bytes())


class Elements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


class TestPlan(unittest.TestCase):
    def test_fixture(self):
        data = fixture()
        imp,alerts,subs,total = validate(data)
        self.assertEqual(total,484)
        self.assertEqual(len(json.loads(imp)),2)
        self.assertEqual(set(json.loads(imp)[0]),set(P['FIELDS']))
        self.assertIn('00:00:16,500 --> 00:00:18,917',subs[0])
        self.assertTrue(alerts)

    def test_empty(self):
        for x in (None,[],{},dict(title='稿',ratio='9:16',shots=[])):
            with self.assertRaises(invalid):
                validate(x)
        for v in ('',' ','...','\u200b',None,[]):
            self.bad('text',v)

    def bad(self,key,value):
        d=fixture()
        d['shots'][0][key]=value
        with self.subTest(key=key), self.assertRaises(invalid):
            validate(d)

    def test_input_boundaries(self):
        r=fixture()['shots'][0]['refs'][0]
        self.bad('refs',[dict(r,name='../sketch.png')])
        self.bad('sound','请听 https://example.invalid/test')
        self.bad('text','第 30–90 帧抬头。')
        self.bad('seed',10)
        d=fixture()
        d['shots']=[d['shots'][0]]*101
        with self.assertRaises(invalid):
            validate(d)
        with self.assertRaises(invalid):
            decode(b'null'+b' '*P['MAX_BYTES'])

    def test_duplicate(self):
        with self.assertRaises(invalid):
            decode(b'{"frames":360,"frames":124}')
        self.bad('duration_seconds',5)
        self.bad('duration',18)
        self.bad('text','动作时长：5秒，镜头推进。')
        self.bad('text','[Shot 1] 林遥看书。')
        self.bad('text','overall_soundscape: 雨声')

    def test_clock(self):
        self.bad('beats',[dict(end=400,action='越界')])
        self.bad('beats',[dict(end=2,action='未结束')])
        self.bad('beats',[dict(end=80,action='起'),dict(end=80,action='重复'),dict(end=360,action='落')])
        self.bad('beats',[])
        for f in (5,120,361,362,384,True,124.0,'360'):
            self.bad('frames',f)
        for f in [*range(56,346,17),360]:
            d=fixture()
            d['shots']=d['shots'][:1]
            d['shots'][0].update(frames=f,beats=[dict(end=f,action='抬头')])
            self.assertEqual(validate(d)[3],f)

    def test_one_frame_reference_is_one_shot(self):
        d=fixture()
        d['shots']=d['shots'][:1]
        imp,w,c,total=validate(d)
        self.assertEqual((len(json.loads(imp)),w,c,total),(1,[],[],360))

    def test_refs(self):
        self.bad('refs',[])
        r=fixture()['shots'][0]['refs'][0]
        self.bad('refs',[r,r])
        self.bad('refs',[dict(r,role='首')])
        self.bad('refs',[dict(r,basis='字'*121)])
        self.bad('last','伪造')
        d=fixture()
        s=d['shots'][0]
        s.update(mode='multi',refs=[dict(r,name=str(i)) for i in range(9)])
        self.assertIn('Ref2VA',validate(d)[1][0])
        s['refs'].append(dict(r,name='10'))
        with self.assertRaises(invalid):
            validate(d)

    def test_tail(self):
        for key,v in [('mode','multi'),('enter','与前镜不同'),('refs',fixture()['shots'][0]['refs'])]:
            d=fixture()
            d['shots'][1][key]=v
            with self.assertRaises(invalid):
                validate(d)
        d=fixture()
        d['shots'].pop(0)
        with self.assertRaises(invalid):
            validate(d)
        d['previous']=dict(version='V1',exit=d['shots'][0]['enter'])
        validate(d)

    def test_voice(self):
        self.bad('voice','dialogue')
        self.bad('voiceRef',dict(name='样音',ms=5000))
        self.bad('negative','字'*601)
        d=fixture()
        s=d['shots'][0]
        s.update(voice='dialogue',role='林遥',line='听见了。',voiceRef=dict(name='样音',ms=5000))
        with self.assertRaises(invalid):
            validate(d)
        s['mode']='multi'
        validate(d)
        s['voiceRef']['ms']=30001
        with self.assertRaises(invalid):
            validate(d)

    def test_audio(self):
        d=fixture()
        for s in d['shots']:
            s.pop('cues',None)
            s.update(voice='narrator',role='',line='落雨了。',track=dict(name='旁白',offset=0,total=484))
        with self.assertRaises(invalid):
            validate(d)
        s['track']['offset']=360
        validate(d)
        s['track']['total']=483
        with self.assertRaises(invalid):
            validate(d)
        s.update(voice='inner',track=dict(name='心声',offset=0,total=124))
        validate(d)
        s['track']['name']='旁白'
        with self.assertRaises(invalid):
            validate(d)

    def test_cues(self):
        for a,b,t in [(0,0,'杯'),(0,125,'杯'),(1,8,'错字'),(3,5,'杯')]:
            d=fixture()
            d['shots'][1].update(line='一杯',cues=[dict(start=0,end=4,text='一'),dict(start=a,end=b,text=t)])
            with self.assertRaises(invalid):
                validate(d)

    def test_static_board(self):
        d=fixture()
        d['title']='A < B & "示范"'
        d['shots'][0]['text']='书页内容为 <示例> 和 2 < 3。'
        result=validate(d)
        html=P['board'](d,*[result[i] for i in (0,1,3)])
        tree=Elements()
        tree.feed(html)
        self.assertIn('A &lt; B &amp; &quot;示范&quot;',html)
        self.assertIn('2 &lt; 3',html)
        self.assertIn('20.17 秒',html)
        self.assertIn("default-src 'none'",html)
        for tag,attrs in tree.tags:
            self.assertNotIn(tag,('script','img','iframe','form','link','object','embed','示例'))
            self.assertFalse(any(k.startswith('on') or k in ('src','href') for k in attrs))

    def test_output(self):
        d=fixture()
        r=validate(d)
        cwd=os.getcwd()
        with tempfile.TemporaryDirectory() as folder:
            try:
                os.chdir(folder)
                for name in ('','../other','/tmp','x/y','..'):
                    with self.assertRaises(invalid):
                        P['export'](d,r,name)
                P['export'](d,r,'test')
                self.assertEqual(validate(P['read_local']('test/settings.json')),r)
                self.assertEqual(Path('test/script.json').read_text(),r[0])
                self.assertEqual(Path('test/board.html').stat().st_mode & 0o077,0)
                with self.assertRaises(FileExistsError):
                    P['export'](d,r,'test')
                os.symlink('test/script.json','link.json')
                with self.assertRaises(invalid):
                    P['read_local']('link.json')
            finally:
                os.chdir(cwd)


if __name__ == '__main__':
    unittest.main(verbosity=2)
