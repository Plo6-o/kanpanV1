# -*- coding: utf-8 -*-
"""每日数据更新（服务端运行 · GitHub Actions）

为什么在服务端跑：
  同花顺 data.10jqka.com.cn 会对 **浏览器 TLS 指纹** 做拦截（curl 能过、Chrome 不能），
  但服务端 urllib/curl 可以正常取到 → 所以题材归因（reason_type）由这里预取，
  写进 data/zt_YYYYMMDD.json；浏览器端用东财 push2ex 实时拉结构 + 读本文件补归因。

用法：
  python3 tools/update_daily.py              # 抓最近一个交易日
  python3 tools/update_daily.py 20261127     # 指定日期
  python3 tools/update_daily.py 20261127 --no-git
"""
import urllib.request, json, io, os, time, datetime, subprocess, sys, hashlib, re
from collections import Counter

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # gh-pages 根
DATA = os.path.join(REPO, 'data')
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
FIELDS = ('199112,10,9001,330329,330325,9002,330323,330324,1968584,3475914,9004,9006,'
          '330327,133971,133970,1968583,3475916,9005,330326,330328')
THS = 'https://data.10jqka.com.cn/dataapi/limit_up/limit_up_pool'
REF = 'http://data.10jqka.com.cn/datacenterph/limitup/limtupInfo.html'
KEEP = ['code', 'name', 'zdp', 'ltype', 'high', 'lbc', 'open_num', 'fund',
        'fbt', 'lbt', 'turn', 'reason', 'tags']


def get(url, ref=REF):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Referer': ref})
    return urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'ignore')


def fmt_t(ts):
    try:
        return datetime.datetime.fromtimestamp(int(ts)).strftime('%H:%M')
    except Exception:
        return '—'


def fetch_ths(date):
    """同花顺涨停池（翻页取全量）"""
    rows, meta = [], None
    page = 1
    while page <= 12:
        u = ('%s?page=%d&limit=100&field=%s&filter=HS,GEM2STAR'
             '&order_field=330324&order_type=0&date=%s' % (THS, page, FIELDS, date))
        try:
            j = json.loads(get(u))
        except Exception as e:
            print('  page %d ERR %s' % (page, str(e)[:90]))
            break
        d = j.get('data') or {}
        meta = d
        info = d.get('info') or []
        if not info:
            break
        rows.extend(info)
        print('  page %d +%d (总 %d)' % (page, len(info), len(rows)))
        if len(info) < 100:
            break
        page += 1
        time.sleep(0.3)
    return rows, meta


def to_slim(r):
    try:
        mm = re.search(r'(\d+)板', r.get('high_days') or '')
        tags = [t for t in (r.get('reason_type') or '').split('+') if t]
        return {
            'code': r.get('code'), 'name': r.get('name'),
            'zdp': round(float(r.get('change_rate') or 0), 2),
            'ltype': r.get('limit_up_type') or '换手板',
            'high': str(r.get('high_days') or '首板'),
            'lbc': int(mm.group(1)) if mm else 1,
            'open_num': int(r.get('open_num') or 0),
            'fund': round(float(r.get('order_amount') or 0) / 1e8, 3),
            'fbt': fmt_t(r.get('first_limit_up_time')),
            'lbt': fmt_t(r.get('last_limit_up_time')),
            'turn': round(float(r.get('turnover_rate') or 0), 2),
            'reason': r.get('reason_type') or '',
            'tags': tags,
        }
    except Exception:
        return None


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    date = args[0] if args else None
    if not date:
        d = datetime.datetime.now()
        while d.weekday() >= 5:
            d -= datetime.timedelta(days=1)
        date = d.strftime('%Y%m%d')

    print('抓取涨停池 date=%s' % date)
    raw, meta = fetch_ths(date)
    if not raw:
        print('无数据（可能非交易日或接口临时不可用）→ 保留现有文件不动')
        return 0

    rows = [x for x in (to_slim(r) for r in raw) if x]
    lc = (meta.get('limit_up_count') or {})
    dc = (meta.get('limit_down_count') or {})
    zt = (lc.get('today') or {}).get('num', len(rows))
    zb = (dc.get('today') or {}).get('num', 0)
    lbd = Counter(r['lbc'] for r in rows)
    ltd = Counter(r['ltype'] for r in rows)

    events = []
    ep = os.path.join(DATA, 'events.json')
    if os.path.exists(ep):
        try:
            events = json.load(io.open(ep, encoding='utf-8')).get('events', [])
        except Exception:
            events = []

    snap = {
        'date': date, 'zt': zt, 'zb': zb,
        'ztPrev': (lc.get('yesterday') or {}).get('num', 0),
        'zbPrev': (dc.get('yesterday') or {}).get('num', 0),
        'mx': max([r['lbc'] for r in rows] or [0]),
        'yb': sum(1 for r in rows if r['lbc'] >= 2),
        'yzw': ltd.get('一字板', 0), 'tzb': ltd.get('T字板', 0),
        'fund1': sum(1 for r in rows if r['fund'] >= 1.0),
        'ltype': dict(ltd),
        'lbdist': {str(k): v for k, v in sorted(lbd.items(), reverse=True)},
        'rows': rows, 'events': events,
        'source': '同花顺 limit_up_pool（服务端抓取，含题材归因 reason_type）',
        'note': '分支/角色/关联度/六问由页面本地规则实时重算（engine.js），本文件只存原始行',
    }
    os.makedirs(DATA, exist_ok=True)
    io.open(os.path.join(DATA, 'zt_%s.json' % date), 'w', encoding='utf-8').write(
        json.dumps(snap, ensure_ascii=False, separators=(',', ':')))
    io.open(os.path.join(DATA, 'zt_latest.json'), 'w', encoding='utf-8').write(
        json.dumps(snap, ensure_ascii=False, separators=(',', ':')))
    print('已写入 data/zt_%s.json（%d 行，涨停 %d，跌停 %d）' % (date, len(rows), zt, zb))

    # ---- 更新 manifest（版本心跳） ----
    ver = datetime.datetime.now().strftime('%Y%m%d-%H%M')
    files = {}
    for root, dirs, fs in os.walk(REPO):
        dirs[:] = [x for x in dirs if not x.startswith('.') and x != '可选-Actions工作流']
        for fn in fs:
            if fn.startswith('.'):
                continue
            p = os.path.join(root, fn)
            rel = os.path.relpath(p, REPO)
            try:
                with io.open(p, 'rb') as f:
                    h = hashlib.sha256(f.read()).hexdigest()[:8]
                files[rel] = {'sha': h, 'bytes': os.path.getsize(p)}
            except Exception:
                pass
    man = {
        'version': ver, 'date': date,
        'updated': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
        'note': '行情/涨停池由浏览器直连实时拉取（东财 push2ex）；题材归因为同花顺服务端预取快照',
        'files': files,
        'live': {
            'quote': 'https://qt.gtimg.cn (浏览器直连)',
            'ztpool_browser': 'https://push2ex.eastmoney.com/getTopicZTPool (浏览器直连)',
            'ztpool_server': THS + ' (服务端, 含题材归因)',
            'note': '涨停池支持任意历史交易日 + 翻页取全量',
        },
    }
    io.open(os.path.join(REPO, 'manifest.json'), 'w', encoding='utf-8').write(
        json.dumps(man, ensure_ascii=False, indent=2))
    print('manifest version =', ver)

    # ---- 提交 ----
    if '--no-git' in sys.argv:
        return 0
    try:
        subprocess.run(['git', 'add', '-A'], cwd=REPO, check=True)
        r = subprocess.run(['git', 'commit', '-m', 'data: 自动更新涨停池 %s（涨停 %d）' % (date, zt)],
                           cwd=REPO, capture_output=True, text=True)
        print((r.stdout or '').strip()[-300:] or (r.stderr or '').strip()[-300:])
        if r.returncode == 0:
            subprocess.run(['git', 'push'], cwd=REPO, check=False)
            print('已推送')
    except Exception as e:
        print('提交失败（不影响已写入的数据）:', str(e)[:200])
    return 0


if __name__ == '__main__':
    sys.exit(main())
