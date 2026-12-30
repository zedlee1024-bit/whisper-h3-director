"""Offline authoring for Whisper H3 Director. Only explicit --out writes a new local bundle."""
import argparse
import html
import json
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path

GRID = set(range(56, 346, 17)) | {360}
ROLES = ('人物', '环境', '场景', '道具', '走位', '行程', '上镜尾帧', '画面')
FIELDS = ('title', 'text', 'sound', 'voice', 'role', 'line')
MAX_BYTES = 2 * 1024 * 1024
WRAPPER = re.compile(r'\[\s*shot\s*\d+\s*\]|<\s*(?:picture|subject|audio|video)\s*\d+\s*>|'
                     r'\b(?:integrated_multimodal_description|overall_soundscape|non_diegetic_music|'
                     r'subject_definitions|retention_analysis|detailed_description|duration_seconds|duration)\s*[:：=]|'
                     r'For the target video,|(?:\d+\s*[-–~至]\s*\d+\s*帧)|【(?:接续状态|画幅风格|时间轴分镜|核心人物|强制禁止项)】', re.I)
TIME = re.compile(r'\d+\s*[:：]\s*\d{2}|\d+(?:\.\d+)?\s*(?:秒|s\b|seconds?\b)', re.I)


class Invalid(ValueError):
    pass


def need(ok, field, why):
    if not ok:
        raise Invalid(f'{field} · {why}')


def pairs(items):
    obj = {}
    for k, v in items:
        need(k not in obj, 'JSON', '同名字段重复，不能用后值覆盖前值')
        obj[k] = v
    return obj


def constant(_):
    raise Invalid('JSON 数字必须有限')


def decode(raw):
    need(len(raw) <= MAX_BYTES, 'JSON', '分镜方案超过 2 MiB，请分批')
    return json.loads(raw.decode('utf-8-sig'), object_pairs_hook=pairs, parse_constant=constant)


def read_local(file):
    path = Path(file)
    need(path.suffix.lower() == '.json', '输入', '只读取本地 JSON 方案')
    need(not path.is_symlink() and path.is_file(), '输入', '请指定普通文件')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as f:
        need(stat.S_ISREG(os.fstat(fd).st_mode), '输入', '只接受普通文件')
        return decode(f.read(MAX_BYTES + 1))


def schema(o, label, required, optional=''):
    need(type(o) is dict, label, '应为对象')
    for key in required.split():
        need(key in o, label, '缺少 ' + key)
    need(not (o.keys() - set((required+' '+optional).split())), label,
         '有未定义字段，时长只填 frames，不能附带额外参数')


def string(v, label, limit, empty=False):
    need(type(v) is str and (empty or v.strip()), label, '须提供非空文本')
    need(not re.search(r'(?i)\b(?:https?|file|data)://|\bBearer\s+[a-z0-9._-]+|-----BEGIN [^\n]*PRIVATE KEY',v),
         label,'不要放入网址、访问令牌或私钥')
    need(v == v.strip(), label, '移除首尾空白')
    need(not any(unicodedata.category(c) in ('Cc','Cf','Cs','Zl','Zp') for c in v),
         label, '每项限单行可见文本，去除控制符和隐藏格式')
    need(len(v.encode('utf-16-le')) // 2 <= limit, label, f'超过 {limit} 个 UTF-16 单位')
    return v


def alias(v, label):
    string(v, label, 128)
    need(not re.search(r"[/\\:?&#=]",v) and v not in ('.','..'),label,'请用素材代号，不要填路径或网址')
    return v


def number(v, label, low, high):
    need(type(v) is int and low <= v <= high, label, f'须为 {low} 到 {high} 的整数')
    return v


def prose(v, label, limit):
    string(v, label, limit)
    need(any(c.isalnum() for c in v), label, '须有实际文字内容')
    need(not WRAPPER.search(v), label, '只写画布内容，移除模型封装和内部栏名')
    need(not TIME.search(v), label, '时间写入结构化帧字段，避免重复时间线')
    return v


def seconds(f):
    return f'{f/24:.2f}'


def stamp(f):
    ms = (f * 1000 + 12) // 24
    return f'{ms//3600000:02d}:{ms//60000%60:02d}:{ms//1000%60:02d},{ms%1000:03d}'


def refs_for(s, label, warnings):
    mode = s['mode']
    need(mode in ('frame','multi'), label, 'mode 只支持 frame 或 multi')
    refs = s['refs']
    maximum = 2 if mode == 'frame' else 9
    need(type(refs) is list and 1 <= len(refs) <= maximum, label,
         f'{mode} 需要 1 至 {maximum} 张图')
    used = set()
    for j, r in enumerate(refs, 1):
        at = f'{label}.refs[{j}]'
        schema(r, at, 'name role basis')
        name = alias(r['name'], at+'.name')
        key = unicodedata.normalize('NFKC', name).casefold()
        need(key not in used, at, '同一参考图重复')
        used.add(key)
        need(r['role'] in ROLES, at, '参考图类型不受画布支持')
        prose(r['basis'], at+'.basis', 120)
    if mode == 'multi':
        warnings.append(label+' 需现场核实 Ref2VA，图片按顺序发送，首尾均不锁定')
    if s['join'] == 'tail':
        need(mode == 'frame' and refs[0]['role'] == '上镜尾帧', label,
             '连续接镜必须将实际上一镜尾帧作为 frame 第一图')
    if mode == 'frame' and refs[0]['role'] == '上镜尾帧':
        need(s['join'] == 'tail', label, '以尾帧起镜时使用 tail')


def sound_for(s, label, tracks, samples, warnings):
    voice = s['voice']
    need(voice in ('silent','dialogue','narrator','inner'), label, '声音角色错误')
    role = string(s.get('role',''), label+'.role', 120, True)
    line = string(s.get('line',''), label+'.line', 2000, voice=='silent')
    need(bool(role) == (voice=='dialogue'), label, '仅 dialogue 填唯一说话人及声线')
    if voice == 'dialogue':
        need(any(c.isalnum() for c in role), label, '说话人不能为空')
        need(not re.search(r'[、|&＋+]|和.+齐声',role), label, '多人对白应拆镜')
    if voice != 'silent':
        need(any(c.isalnum() for c in line),label,'台词缺少可发声内容')
    if voice != 'silent' and len(re.sub(r'\s','',line)) > s['frames']*5/24:
        warnings.append(label+' 台词偏密，按实际语速复听并保留气口')
    if voice == 'dialogue' and 'voiceRef' not in s:
        warnings.append(label+' 未指定参考音色，声线描述不能保证同一音色')
    if 'voiceRef' in s:
        sample = s['voiceRef']
        need(s['mode']=='multi' and voice in ('dialogue','narrator'), label,
             '音色参考要求 multi 且使用人物对白或旁白')
        schema(sample, label+'.voiceRef', 'name ms')
        alias(sample['name'], label+'.voiceRef.name')
        number(sample['ms'], label+'.voiceRef.ms', 1, 30000)
        key = (voice,role)
        need(samples.setdefault(key,sample)==sample, label,'同一角色或旁白的样音冲突')
        warnings.append(label+' 需确认样音有权使用、单人干声及 Ref2VA 音频输入可用')
    external = voice == 'inner' or (voice == 'narrator' and 'voiceRef' not in s)
    need(('track' in s) == external, label, '内心声和外录旁白须提供 track，其他声音不附外录轨')
    if external:
        t = s['track']
        schema(t, label+'.track','name offset total')
        name = alias(t['name'], label+'.track.name')
        total = number(t['total'],label+'.track.total',1,24*86400)
        a = number(t['offset'],label+'.track.offset',0,total)
        b = a+s['frames']
        need(b <= total,label,'外录音轨不足以覆盖本镜')
        if voice=='narrator':
            need(tracks.setdefault('narrator',(name,total))==(name,total),label,'同一批镜头使用同一整集旁白轨')
            need(all(b<=x or a>=y for x,y in tracks['used']),label,'旁白取用区间重叠')
            tracks['used'].append((a,b))
        else:
            need(name not in tracks['inner'],label,'每镜内心声使用独立录音')
            tracks['inner'].add(name)
        need(tracks.get('narrator',(None,))[0] not in tracks['inner'],label,'旁白与内心声不能共用轨道')
    if 'cues' in s:
        cues = s['cues']
        need(line and type(cues) is list and 1<=len(cues)<=300,label,'字幕必须对应原文且为 1 至 300 条')
        prev = 0
        for c in cues:
            schema(c,label+'.cues','start end text')
            a = number(c['start'],label+'.cues.start',prev,s['frames']-1)
            prev = number(c['end'],label+'.cues.end',a+1,s['frames'])
            string(c['text'],label+'.cues.text',2000)
        tight = lambda x: ''.join(x.split())
        need(tight(''.join(c['text'] for c in cues)) == tight(line),label,'字幕与台词原文不一致')
    elif line:
        warnings.append(label+' 未细分字幕，预排为全镜，正式字幕需按实际发声复核')


def validate(plan):
    schema(plan,'方案','title ratio shots','previous')
    string(plan['title'],'title',256)
    need(plan['ratio'] in ('9:16','16:9'),'ratio','本工具仅支持横竖两种画幅')
    shots = plan['shots']
    need(type(shots) is list and 1<=len(shots)<=100,'shots','一批限 1 至 100 镜')
    prev = plan.get('previous')
    if 'previous' in plan:
        schema(prev,'previous','version exit')
        alias(prev['version'],'previous.version')
        string(prev['exit'],'previous.exit',600)
    rows, warnings, captions = [], [], []
    tracks, samples = {'used':[], 'inner':set()}, {}
    base = 0
    for i,s in enumerate(shots,1):
        at = f'第{i}镜'
        schema(s,at,'title frames text sound voice mode refs join enter exit beats',
               'role line negative cues voiceRef track')
        string(s['title'],at+'.title',128)
        f = s['frames']
        need(type(f) is int and f in GRID,at+'.frames','不在预设时长选项内，15 秒填 360')
        need(s['join'] in ('new','tail','cut','bridge'),at+'.join','衔接类型错误')
        if s['join']=='tail':
            need(prev is not None and prev['exit']==s['enter'],at,'缺少上一镜或接续姿态不同')
        string(s['enter'],at+'.enter',600)
        string(s['exit'],at+'.exit',600)
        refs_for(s,at,warnings)
        sound_for(s,at,tracks,samples,warnings)
        prose(s['text'],at+'.text',4500)
        prose(s['sound'],at+'.sound',1000)
        if 'negative' in s:
            string(s['negative'],at+'.negative',600)
            warnings.append(at+' 负面词启用独立 CFG，核实节点与渲染成本')
        beats = s['beats']
        need(type(beats) is list and 1<=len(beats)<=f,at,'需提供按帧计时的动作节拍')
        parts = [s['text']]
        start = 0
        for j,beat in enumerate(beats,1):
            loc = f'{at}.beats[{j}]'
            schema(beat,loc,'end action')
            end = number(beat['end'],loc+'.end',start+1,f)
            action = prose(beat['action'],loc+'.action',900)
            parts.append(f'{seconds(start)}–{seconds(end)}秒，{action}')
            start = end
        need(start==f,at,'最后动作须覆盖至片尾')
        row = {k:s.get(k,'') for k in FIELDS}
        row['text'] = string(' '.join(parts),at+'.text 合并后',4500)
        rows.append(row)
        if row['line']:
            for c in s.get('cues',[dict(start=0,end=f,text=row['line'])]):
                captions.append(f"{len(captions)+1}\n{stamp(base+c['start'])} --> {stamp(base+c['end'])}\n{c['text']}\n")
        base += f
        prev = s
    imp = json.dumps(rows,ensure_ascii=False,indent=2)+'\n'
    need(len(imp.encode('utf-16-le'))//2<=100000,'剧本','导入稿超过 10 万字符，请分批')
    need(len((json.dumps(plan,ensure_ascii=False,indent=2)+'\n').encode())<=MAX_BYTES,
         '方案','格式化后超过 2 MiB，请分批')
    return imp,warnings,captions,base


STYLE = """
:root{color:#192f32;background:#f4f3ed;font:16px/1.7 system-ui,sans-serif}
body{max-width:980px;padding:32px 5%;margin:auto;overflow-wrap:anywhere}
header{background:#143a3a;color:#fcfaf5;border-radius:16px;padding:26px 32px}
h1,h2,p{margin:5px 0}h1{font-size:clamp(24px,4vw,36px)}h2{font-size:22px}
header b,header small{color:#afdaca}small{letter-spacing:.09em}
article{background:white;border:1px solid #d6ded7;border-radius:12px;margin:20px auto;padding:24px}
aside{border-left:4px solid #bd6e34;padding:6px 16px;margin:20px auto;background:#fff7e6}
section{display:grid;grid-template-columns:6.3em 1fr;gap:16px;border-top:1px solid #e7ebe5;padding:8px 0}
section b{color:#246755}span{white-space:pre-wrap}strong{color:#a34c1f}
summary{cursor:pointer}details{margin-top:10px}
@media(max-width:550px){section{display:block}section b{display:block}article,header{padding:15px}}
@media print{body{padding:0}article,section{break-inside:avoid}details{display:none}}
"""


def board(plan, imp, warnings, total):
    esc = html.escape
    def field(key,value):
        return '<section><b>'+esc(key)+'</b><span>'+esc(value)+'</span></section>'
    title = esc(plan['title'])
    rows = json.loads(imp)
    body = ['<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
            """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">""",
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            '<title>'+title+'</title><style>'+STYLE+'</style></head><body>',
            '<header><small>Whisper H3　／　分镜导演　·　离线分镜</small><h1>'+title+'</h1>',
            f"<b>{len(rows)} 镜　·　{seconds(total)} 秒　·　{plan['ratio']}　·　24 fps</b>",
            '<p>结构校验通过　·　'+str(len(warnings))+' 条提醒　·　未验证素材、GPU 或成片</p></header>',
            '<aside>仅导入 script.json。画布可能使用默认时长，逐镜复核帧数、参考图、声音绑定、负面词和字幕。',
            ''.join('<p>'+esc(w)+'</p>' for w in warnings),'</aside>']
    if 'previous' in plan:
        body.append(field('上镜版本',plan['previous']['version']))
    pos = 0
    for i,(s,r) in enumerate(zip(plan['shots'],rows),1):
        f = s['frames']
        body.extend(['<article>',f'<small>{pos//1440:02d}′{(pos%1440)/24:05.2f}″　/　{f} 帧　·　{seconds(f)} 秒</small>',
                     f"<h2>{i:02d}　{esc(s['title'])}</h2>",
                     field('衔接',s['join']+' · '+s['enter']),field('动作与运镜',r['text']),
                     field('收尾状态',s['exit']),field('声音',s['voice']+' · '+s['sound'])])
        if r['line']:
            body.append(field('原文', (r['role']+'　' if r['role'] else '')+r['line']))
        body.append('<strong>'+('FL2VA · 锁帧' if s['mode']=='frame' else 'Ref2VA · 顺序参考，首尾自由')+'</strong>')
        for j,ref in enumerate(s['refs']):
            tag = ('首帧','尾帧')[j] if s['mode']=='frame' else '图 '+str(j+1)
            body.append(field(tag,' · '.join(ref[k] for k in ('name','role','basis'))))
        for key,name in [('negative','负面词'),('voiceRef','参考音色'),('track','外录音轨'),('cues','字幕帧区间')]:
            if key in s:
                body.append(field(name,s[key] if key=='negative' else json.dumps(s[key],ensure_ascii=False)))
        if s['voice']=='narrator':
            body.append(field('旁白来源','镜头原声 · 含生成旁白' if 'voiceRef' in s else '整集外录旁白'))
        body.append('</article>')
        pos += f
    return ''.join(body)+'</body></html>\n'


def export(plan, result, folder):
    imp,warnings,captions,total = result
    need(re.fullmatch(r'[\w-]{1,64}',folder), '输出','只接受当前目录下的新文件夹名')
    content = {'script.json':imp,'board.html':board(plan,imp,warnings,total),
               'settings.json':json.dumps(plan,ensure_ascii=False,indent=2)+'\n'}
    if captions:
        content['draft.srt'] = '\n'.join(captions)
    os.mkdir(folder,0o700)
    d = os.open(folder,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name,text in content.items():
            fd = os.open(name,os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,0o600,dir_fd=d)
            with os.fdopen(fd,'w',encoding='utf-8') as out:
                out.write(text)
    finally:
        os.close(d)


def main():
    parser = argparse.ArgumentParser(description='H3 分镜离线校验。输入经确认的本地分镜 JSON，不读取媒体。')
    parser.add_argument('plan')
    parser.add_argument('--out',help='在当前目录下新建交付文件夹，省略则只校验')
    args = parser.parse_args()
    try:
        plan = read_local(args.plan)
        result = validate(plan)
        if args.out is not None:
            export(plan,result,args.out)
    except (ValueError,RecursionError,OSError,OverflowError) as err:
        if isinstance(err,Invalid):
            msg = str(err)
        elif isinstance(err,FileExistsError):
            msg = '输出目录已存在，未覆盖'
        elif isinstance(err,json.JSONDecodeError):
            msg = f'JSON 格式错误，第 {err.lineno} 行第 {err.colno} 列'
        elif isinstance(err,OSError):
            msg = '读写失败，请检查权限、文件和可用空间。勿使用未完成的目录'
        else:
            msg = '编码、嵌套或数值非法'
        print('未完成 · '+msg,file=sys.stderr)
        return 1
    print(f"离线结构校验通过 · {len(plan['shots'])} 镜 · {result[3]} 帧 · {seconds(result[3])} 秒")
    for warning in result[1]:
        print('提醒 · '+warning)
    print('未核实真实素材、服务可用性和渲染效果。导入后手动核对非剧本参数。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
