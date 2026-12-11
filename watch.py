#!/usr/bin/env python3
"""omron-watch-table - watch table thoi gian thuc cho PLC Omron CP2E qua FINS/UDP hoac USB (chi doc).

  python watch.py catalog FILE.cxt [--csv OUT.csv]      lap danh sach dia chi tu chuong trinh
  python watch.py run FILE.cxt [--ip IP | --usb] [...]  doc PLC lien tuc + web http://127.0.0.1:8765
                                                        + live/<project>/history/*.csv (--csv-every N, 0 = tat)
  python watch.py sim FILE.cxt [--port 9600]            PLC gia lap de test (khong can PLC that)
  python watch.py snap [--cat ..] [--grep RE] [--nonzero] [--changed S]   xem gia tri hien tai
  python watch.py events [--last N] [--grep RE]         xem cac thay doi gan day
  python watch.py read --ip IP|--usb ADDR...            doc 1 lan vai dia chi (vd W15.01 D600 T100)
  python watch.py ping --ip IP|--usb                    kiem tra ket noi FINS, model, che do PLC
  python watch.py launch [FILE.cxt]                     menu: chon file, PLC that/gia lap, mo trinh duyet (watch_table.bat)

Moi output tren console la ASCII (console Windows o may nay dung cp936).
"""
import argparse
import csv
import glob
import json
import os
import re
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from wt import addr as A, catalog as C, cxt, fins, poller as P  # noqa: E402

LIVE = os.path.join(HERE, 'live')
DEFAULT_URL = 'http://127.0.0.1:8765'


def asc(s, limit=None):
    s = str(s).encode('ascii', 'backslashreplace').decode('ascii')
    return s[:limit - 3] + '...' if limit and len(s) > limit else s


def slug(path):
    return re.sub(r'[^a-z0-9]+', '_', os.path.splitext(os.path.basename(path))[0].lower()).strip('_') or 'plc'


def load_catalog(path):
    prog = cxt.load(path)
    return C.build(prog)


def connect(a, ip):
    if a.usb:
        return fins.FinsUsbClient(a.timeout)
    return fins.FinsUdpClient(ip, a.port, a.plc_node, a.node, a.local_port, a.timeout)


def build_meta(cat, ip='', plc_node=None, local_node=None):
    p = cat.program
    return {
        'project': p.name, 'slug': slug(p.path), 'cxt': os.path.abspath(p.path), 'device': p.device,
        'plc_ip': ip or p.ip, 'plc_node': plc_node, 'local_node': local_node,
        'categories': C.CATEGORIES, 'unknown_instr': cat.unknown_instr,
        'entries': [e.to_meta() for e in cat.entries],
    }


# ---------------- catalog ----------------
def cmd_catalog(a):
    cat = load_catalog(a.cxt)
    p = cat.program
    print('Project: %s   PLC: %s   IP trong file: %s   encoding: %s' % (asc(p.name), p.device, p.ip, p.encoding))
    print('Rung: %d   symbol: %d   dia chi theo doi: %d' % (len(p.rungs), len(p.symbols), len(cat.entries)))
    counts = {}
    for e in cat.entries:
        counts[e.category] = counts.get(e.category, 0) + 1
    for c, label in C.CATEGORIES:
        if counts.get(c):
            print('  %-13s %4d  %s' % (c, counts[c], label))
    if cat.unknown_instr:
        print('Lenh chua biet vai tro toan hang (coi la doc): %s' % ', '.join(
            '%s x%d' % kv for kv in sorted(cat.unknown_instr.items())))
    plan = P.ReadPlan(cat.entries)
    print('Ke hoach doc: %d lenh FINS moi chu ky' % len(plan.requests))
    for r in plan.requests:
        print('    %s' % r[0])
    if a.list:
        cats = set(a.list.split(',')) if a.list != 'all' else None
        for e in cat.entries:
            if cats is None or e.category in cats:
                print('%-10s %-12s refs=%-3d %s' % (e.key, e.category, e.refs, asc(e.comment, 90)))
    if a.csv:
        with open(a.csv, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(['dia_chi', 'loai', 'nhom', 'mo_ta', 'sv', 'so_rung', 'ghi_boi', 'doc_boi', 'tag'])
            for e in cat.entries:
                m = e.to_meta()
                w.writerow([e.key, e.kind, e.category, e.comment, e.sv, e.refs,
                            ' '.join(m['writers']), ' '.join(m['readers']), ' '.join(e.tags)])
        print('Da ghi %s' % asc(a.csv))
    return 0


# ---------------- run ----------------
def cmd_run(a):
    from wt import web
    cat = load_catalog(a.cxt)
    a.usb = a.usb or (cat.program.usb and not a.ip)
    ip = 'USB' if a.usb else a.ip or cat.program.ip
    if not ip:
        print('Khong co IP: dung --ip hoac --usb')
        return 2
    client = connect(a, ip)
    meta = build_meta(cat, ip, client.plc_node, client.local_node)
    plan = P.ReadPlan(cat.entries, max_gap=a.gap)
    store = P.Store(meta)
    files = P.LiveFiles(a.live, meta)
    store.listeners.append(files.on_event)
    print('Du an   : %s  (%d dia chi, %d lenh FINS/chu ky)' % (asc(meta['project']), len(cat.entries),
                                                              len(plan.requests)))
    print('PLC     : %s' % client.desc)
    if not a.usb and client.plc_node == client.local_node:
        print('CANH BAO: node may nay trung node PLC -> dung --node N (khac PLC va SCADA)')
    if not a.no_web:
        try:
            web.serve(store, meta, a.http_host, a.http_port)
        except OSError as e:
            print('LOI: khong mo duoc web o cong %d (%s). Dung --http-port khac.' % (a.http_port, asc(e)))
            return 2
        url = 'http://%s:%d' % ('127.0.0.1' if a.http_host in ('0.0.0.0', '') else a.http_host, a.http_port)
        print('Web     : %s' % url)
        if a.open:
            import webbrowser
            webbrowser.open(url)
    print('File    : %s  (snapshot.txt, snapshot.json, events.log)' % asc(files.dir))
    hist = P.HistoryCsv(files.dir, meta, a.csv_every) if a.csv_every > 0 else None
    if hist:
        print('CSV     : %s  (toan bo gia tri moi %gs, %d cot; tat: --csv-every 0)'
              % (asc(hist.dir), a.csv_every, len(hist.header)))
    print('CHI DOC: app khong ghi gi xuong PLC. Ctrl+C de dung.')
    try:
        info = client.controller_data()
        print('Model   : %s  %s' % (asc(info['model']), asc(info['version'])))
    except (fins.FinsError, fins.FinsTimeout) as e:
        print('Model   : khong doc duoc (%s)' % asc(e))
    pl = P.Poller(client, plan, cat.entries, store, a.interval, not a.timer_binary)
    last = [0.0]
    connects = [0]
    hist_err = ['']

    def hist_write(snap):
        hist.write(snap)
        if hist.error != hist_err[0]:  # bao 1 lan khi loi bat dau / het loi, khong in moi giay
            hist_err[0] = hist.error
            print('CANH BAO: khong ghi duoc CSV lich su: %s' % asc(hist.error) if hist.error
                  else 'CSV lich su: ghi lai binh thuong (%s)' % asc(hist.path))

    def on_connect():
        connects[0] += 1
        snap = store.snapshot()
        files.write_baseline(snap, 'ket noi PLC' if connects[0] == 1 else 'ket noi lai PLC')
        if hist:
            hist_write(snap)

    def tick():
        snap = None
        if time.time() - last[0] >= 1.0:
            last[0] = time.time()
            snap = store.snapshot()
            files.write_snapshot(snap)
        if hist and hist.due(store.connected, store.last_ok):
            hist_write(snap or store.snapshot())

    try:
        pl.run(tick, on_connect)
    except KeyboardInterrupt:
        pass
    store.system_event('dung theo doi')
    files.write_snapshot(store.snapshot())
    if hist:
        hist.write(store.snapshot())  # dong cuoi, neu co lan doc moi chua ghi
        hist.close()
        if hist.rows:
            print('\nCSV lich su: %d dong, file cuoi %s' % (hist.rows, asc(hist.path)))
    print('\nDa dung. Tong %d lenh FINS.' % client.requests)
    return 0


# ---------------- sim ----------------
def cmd_sim(a):
    import threading
    from wt.sim import SimPlc
    cat = load_catalog(a.cxt)
    sim = SimPlc(a.host, a.port)
    sim.start()
    if not a.no_activity:
        threading.Thread(target=sim.activity, args=(cat.entries,), daemon=True).start()
    print('PLC gia lap FINS/UDP tai %s:%d (%d dia chi tu %s). Ctrl+C de dung.'
          % (a.host, sim.port, len(cat.entries), asc(os.path.basename(a.cxt))))
    print('Chay app: python watch.py run "%s" --ip 127.0.0.1 --port %d --plc-node 1 --node 2'
          % (asc(a.cxt), sim.port))
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        sim.stop()
    return 0


# ---------------- snap / events (cho Claude) ----------------
def _fetch(url):
    with urllib.request.urlopen(url, timeout=2) as r:
        return json.loads(r.read().decode('utf-8'))


def _load_live(url):
    try:
        return _fetch(url + '/api/meta'), _fetch(url + '/api/values'), 'web'
    except OSError:
        snaps = sorted(glob.glob(os.path.join(LIVE, '*', 'snapshot.json')), key=os.path.getmtime)
        if not snaps:
            return None, None, None
        d = os.path.dirname(snaps[-1])
        with open(os.path.join(d, 'meta.json'), encoding='utf-8') as f:
            meta = json.load(f)
        with open(snaps[-1], encoding='utf-8') as f:
            return meta, json.load(f), 'file ' + snaps[-1]


def cmd_snap(a):
    meta, snap, src = _load_live(a.url)
    if meta is None:
        print('Chua co du lieu: chay "python watch.py run FILE.cxt" truoc')
        return 1
    age = time.time() - snap['time']
    print('%s | %s | PLC %s | ket noi=%s | chu ky %dms | PLC mode=%s | du lieu cach day %.1fs'
          % (asc(meta['project']), src if src == 'web' else 'tu file', meta['plc_ip'],
             'OK' if snap['connected'] else 'MAT', snap['cycle_ms'], snap['plc'].get('mode', '?'), age))
    for e in snap['errors']:
        print('LOI DOC: ' + asc(e))
    cats = set(a.cat.split(',')) if a.cat else None
    rx = re.compile(a.grep, re.I) if a.grep else None
    labels = dict(meta['categories'])
    cur = None
    shown = 0
    for m in meta['entries']:
        if cats and m['cat'] not in cats:
            continue
        v, ts = snap['values'].get(m['key'], [None, 0])
        if rx and not (rx.search(m['key']) or rx.search(m['comment'] or '')):
            continue
        if a.nonzero and not (v[0] if isinstance(v, list) else v):
            continue
        if a.changed and (not ts or snap['time'] - ts > a.changed):
            continue
        if m['cat'] != cur:
            cur = m['cat']
            print('== %s ==' % labels.get(cur, cur))
        print('%-10s %-22s %-12s %s' % (m['key'], P.fmt_value(m['kind'], v, m['dword']),
                                        P.now_str(ts) if ts else '', asc(m['comment'], 80)))
        shown += 1
    print('(%d dia chi)' % shown)
    return 0


def cmd_events(a):
    rx = re.compile(a.grep, re.I) if a.grep else None
    try:
        meta = _fetch(a.url + '/api/meta')
        evs = _fetch(a.url + '/api/events?after=0&limit=20000')['events']
    except OSError:
        logs = sorted(glob.glob(os.path.join(LIVE, '*', 'events.log')), key=os.path.getmtime)
        if not logs:
            print('Chua co events.log')
            return 1
        with open(logs[-1], encoding='ascii', errors='replace') as f:
            lines = [ln.rstrip() for ln in f if ln.strip()]
        lines = [ln for ln in lines if not rx or rx.search(ln)]
        print('\n'.join(lines[-a.last:]))
        return 0
    com = {m['key']: m['comment'] for m in meta['entries']}
    out = []
    for e in evs:
        if e['key'] == '*':
            line = '%s  *** %s' % (P.now_str(e['ts']), e['note'])
        elif e['note']:
            line = '%s  %-10s %s' % (P.now_str(e['ts']), e['key'], e['note'])
        else:
            line = '%s  %-10s %s -> %s  | %s' % (P.now_str(e['ts']), e['key'], e['old'], e['new'],
                                                (com.get(e['key']) or '')[:70])
        if not rx or rx.search(line):
            out.append(asc(line))
    print('\n'.join(out[-a.last:]))
    print('(%d / %d thay doi)' % (min(a.last, len(out)), len(out)))
    return 0


# ---------------- read / ping ----------------
def cmd_read(a):
    comments = {}
    ip = a.ip
    if a.cxt:
        cat = load_catalog(a.cxt)
        comments = {e.key: e.comment for e in cat.entries}
        a.usb = a.usb or (cat.program.usb and not ip)
        ip = ip or cat.program.ip
    entries = []
    for t in a.addrs:
        ad = A.parse(t)
        if ad is None:
            print('Dia chi khong hop le: %s' % asc(t))
            return 2
        kind = 'timer' if ad.area == 'T' else 'counter' if ad.area == 'C' else 'bit' if ad.is_bit else 'word'
        entries.append(C.Entry(ad.key, ad, kind))
    client = connect(a, ip)
    raw, errors = P.ReadPlan(entries).execute(client)
    vals = P.decode(entries, raw, not a.timer_binary)
    for e in entries:
        print('%-10s %-22s %s' % (e.key, P.fmt_value(e.kind, vals.get(e.key)), asc(comments.get(e.key, ''), 80)))
    for er in errors:
        print('LOI: ' + asc(er))
    return 1 if errors else 0


def cmd_ping(a):
    client = connect(a, a.ip)
    print('Gui toi %s' % client.desc)
    try:
        info = client.controller_data()
        print('Model  : %s  version %s' % (asc(info['model']), asc(info['version'])))
        st = client.controller_status()
        print('Trang thai: %s  che do: %s  loi nang=0x%04X  loi nhe=0x%04X'
              % (st['status'], st['mode'], st.get('fatal', 0), st.get('non_fatal', 0)))
        return 0
    except (fins.FinsError, fins.FinsTimeout) as e:
        print('LOI: %s' % asc(e))
        if not a.usb:
            print('Kiem tra: IP/subnet, node (--plc-node, --node), thu --local-port 9600, firewall Windows cho python.')
        return 1


# ---------------- launch: menu cho watch_table.bat ----------------
ROOT = os.path.dirname(HERE)
SKIP_DIRS = {'old', 'none', '00_original', '01_origin', '00basic', 'out_sourece', '__macosx', '__pycache__',
             '.claude', '.git', 'live', 'tests'}
LAUNCH_CFG = os.path.join(LIVE, 'launcher.json')


def find_programs(root=ROOT):
    """File .cxt dang lam viec trong workspace (bo qua ban cu old/none va ban goc)."""
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x.lower() not in SKIP_DIRS)
        out += [os.path.join(d, f) for f in sorted(files) if f.lower().endswith('.cxt')]
    return out


def cxt_conn(path):
    """Ket noi khai bao trong file .cxt: 'USB', dia chi IP hoac ''."""
    try:
        with open(path, 'rb') as f:
            head = f.read(20000)
        if b'NET:SYNCUSB' in head:
            return 'USB'
        m = re.search(rb'IPADDR:([\d.]+)', head)
        return m.group(1).decode('ascii') if m else ''
    except OSError:
        return ''


def ask(prompt, default=''):
    try:
        s = input(prompt).strip().strip('"').strip()
    except EOFError:
        print()
        if default:
            return default
        raise SystemExit('Khong co du lieu nhap, thoat.')
    return s or default


def _cfg_load():
    try:
        with open(LAUNCH_CFG, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _cfg_save(cfg):
    os.makedirs(LIVE, exist_ok=True)
    with open(LAUNCH_CFG, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, indent=1)


def _app_on_port(port):
    """Ten du an neu watch table dang chay o cong nay, nguoc lai None."""
    try:
        return _fetch('http://127.0.0.1:%d/api/meta' % port).get('project') or '?'
    except (OSError, ValueError, AttributeError):
        return None


def _port_free(port):
    import socket
    s = socket.socket()
    try:
        s.bind(('127.0.0.1', port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _pick_file(cfg):
    progs = find_programs()
    last = cfg.get('cxt', '')
    default = ''
    print('Chon chuong trinh PLC:')
    for i, p in enumerate(progs, 1):
        mark = ''
        if last and os.path.normcase(os.path.abspath(p)) == os.path.normcase(last):
            default, mark = str(i), '  <- lan truoc'
        print('  %2d) %-64s %-15s%s' % (i, asc(os.path.relpath(p, ROOT).replace('\\', '/')), cxt_conn(p), mark))
    if last and not default and os.path.isfile(last):
        default = last
        print('  Enter = lan truoc: %s' % asc(last))
    print('  (hoac keo tha file .cxt vao cua so nay roi Enter)')
    while True:
        hint = ' [Enter = %s]' % (default if default.isdigit() else 'lan truoc') if default else ''
        s = ask('> Chon file%s: ' % hint, default)
        if s.isdigit() and 1 <= int(s) <= len(progs):
            return progs[int(s) - 1]
        if s.lower().endswith('.cxt') and os.path.isfile(s):
            return s
        print('  Khong hop le: nhap so 1-%d hoac duong dan file .cxt' % len(progs))


def cmd_launch(a):
    try:
        return _launch(a)
    except KeyboardInterrupt:
        print('\nDa huy.')
        return 0


def _launch(a):
    cfg = _cfg_load()
    print('=' * 78)
    print('  WATCH TABLE PLC Omron qua mang hoac USB  -  CHI DOC, khong ghi gi xuong PLC')
    print('=' * 78)

    port = a.http_port
    running = _app_on_port(port)
    if running:
        url = 'http://127.0.0.1:%d' % port
        print('Watch table DANG CHAY o %s (du an %s).' % (url, asc(running)))
        s = ask('> Enter = mo trinh duyet toi phien do;  m = chay them phien moi o cong khac: ', 'o')
        if s.lower() != 'm':
            if not a.no_browser:
                import webbrowser
                webbrowser.open(url)
            return 0
    while not _port_free(port):
        port += 1

    path = os.path.abspath(a.cxt or _pick_file(cfg))
    if not os.path.isfile(path):
        print('Khong thay file: %s' % asc(path))
        return 2
    file_ip = cxt_conn(path)
    file_usb = file_ip == 'USB'
    if file_usb:
        file_ip = ''
    files_cfg = cfg.setdefault('files', {})
    prev = files_cfg.get(os.path.normcase(path), {})

    if a.sim:
        mode = 'sim'
    elif a.usb:
        mode = 'usb'
    elif a.ip:
        mode = 'real'
    else:
        modes = {'1': 'real', '2': 'sim', '3': 'usb'}
        dflt = prev.get('mode') or ('usb' if file_usb else 'real')
        dflt = next(k for k, v in modes.items() if v == dflt)
        print()
        print('Ket noi:')
        print('   1) PLC that qua mang  (IP trong file: %s)' % (file_ip or 'khong co'))
        print('   2) PLC gia lap        (demo, gia tri ngau nhien, khong can PLC)')
        print('   3) PLC that qua USB   (CX-Programmer phai offline)')
        s = ''
        while s not in modes:
            s = ask('> Chon [Enter = %s]: ' % dflt, dflt)
        mode = modes[s]

    sim = None
    if mode == 'real':
        ip = a.ip
        if not ip:
            dip = prev.get('ip') or file_ip
            while not re.fullmatch(r'\d{1,3}(\.\d{1,3}){3}', ip or ''):
                ip = ask('> IP PLC%s: ' % (' [Enter = %s]' % dip if dip else ''), dip)
        node = a.node
        if node is None:
            plc_node = a.plc_node if a.plc_node is not None else int(ip.split('.')[-1])
            dn = prev.get('node') or int(fins.local_ip_for(ip).split('.')[-1])
            if dn == plc_node:
                dn = plc_node % 254 + 1
            print('  Node FINS cua may nay phai KHAC node PLC (%d) va KHAC node cua SCADA.' % plc_node)
            s = ''
            while not (s.isdigit() and 1 <= int(s) <= 254 and int(s) != plc_node):
                s = ask('> Node may nay [Enter = %d]: ' % dn, str(dn))
            node = int(s)
        argv = ['run', path, '--ip', ip, '--port', str(a.port), '--node', str(node),
                '--timeout', str(a.timeout), '--local-port', str(a.local_port)]
        if a.plc_node is not None:
            argv += ['--plc-node', str(a.plc_node)]
        if a.timer_binary:
            argv.append('--timer-binary')
        argv += ['--csv-every', str(a.csv_every)]
        files_cfg[os.path.normcase(path)] = {'mode': 'real', 'ip': ip, 'node': node}
    elif mode == 'usb':
        argv = ['run', path, '--usb', '--timeout', str(a.timeout), '--csv-every', str(a.csv_every)]
        if a.timer_binary:
            argv.append('--timer-binary')
        files_cfg[os.path.normcase(path)] = dict(prev, mode='usb')
    else:
        import threading
        from wt.sim import SimPlc
        sim = SimPlc('127.0.0.1', 0)
        sim.start()
        threading.Thread(target=sim.activity, args=(load_catalog(path).entries,), daemon=True).start()
        print('PLC GIA LAP tai 127.0.0.1:%d: gia tri ngau nhien, KHONG phai PLC that.' % sim.port)
        argv = ['run', path, '--ip', '127.0.0.1', '--port', str(sim.port), '--plc-node', '1', '--node', '2',
                '--csv-every', str(a.csv_every)]
        files_cfg[os.path.normcase(path)] = dict(prev, mode='sim')
    cfg['cxt'] = os.path.normcase(path)
    _cfg_save(cfg)

    if port != a.http_port:
        print('Cong %d dang ban, dung cong %d.' % (a.http_port, port))
    argv += ['--http-port', str(port)]
    if not a.no_browser:
        argv.append('--open')
    print()
    try:
        return main(argv)
    finally:
        if sim:
            sim.stop()


def add_conn(p):
    p.add_argument('--usb', action='store_true', help='PLC cam USB qua driver Omron (tu chon neu file .cxt khai bao USB '
                                                      'va khong co --ip); CX-Programmer phai offline')
    p.add_argument('--port', type=int, default=9600, help='cong FINS/UDP cua PLC (mac dinh 9600)')
    p.add_argument('--plc-node', type=int, default=None, help='node FINS cua PLC (mac dinh = octet cuoi IP PLC)')
    p.add_argument('--node', type=int, default=None, help='node FINS cua may nay (mac dinh = octet cuoi IP may nay)')
    p.add_argument('--local-port', type=int, default=0, help='cong UDP local (0 = tu chon; thu 9600 neu PLC '
                                                             'khong tra loi)')
    p.add_argument('--timeout', type=float, default=0.5)
    p.add_argument('--timer-binary', action='store_true', help='PV timer la so nhi phan (mac dinh BCD)')


def add_history(p):
    p.add_argument('--csv-every', type=float, default=1.0,
                   help='ghi TOAN BO gia tri ra live/<project>/history/*.csv moi N giay (mac dinh 1; 0 = tat)')


def main(argv=None):
    sys.stdout.reconfigure(line_buffering=True)  # thay ngay dong khoi dong khi chay nen / qua pipe
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('catalog', help='lap danh sach dia chi tu .cxt')
    p.add_argument('cxt')
    p.add_argument('--csv')
    p.add_argument('--list', help='in danh sach: all hoac nhom,nhom (vd input,output)')
    p.set_defaults(fn=cmd_catalog)

    p = sub.add_parser('run', help='theo doi PLC thoi gian thuc')
    p.add_argument('cxt')
    p.add_argument('--ip', help='IP PLC (mac dinh lay tu file .cxt)')
    add_conn(p)
    add_history(p)
    p.add_argument('--interval', type=float, default=0.2, help='chu ky doc (giay)')
    p.add_argument('--gap', type=int, default=24, help='gop dai word cach nhau <= gap')
    p.add_argument('--http-host', default='127.0.0.1')
    p.add_argument('--http-port', type=int, default=8765)
    p.add_argument('--no-web', action='store_true')
    p.add_argument('--open', action='store_true', help='mo trinh duyet sau khi web chay')
    p.add_argument('--live', default=LIVE)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser('launch', help='menu chon file .cxt + PLC that/gia lap, mo giao dien (dung cho .bat)')
    p.add_argument('cxt', nargs='?', help='file .cxt (keo tha vao .bat); bo trong de chon tu danh sach')
    p.add_argument('--sim', action='store_true', help='chay voi PLC gia lap, khong hoi')
    p.add_argument('--ip', help='IP PLC that, khong hoi')
    add_conn(p)
    add_history(p)
    p.add_argument('--http-port', type=int, default=8765)
    p.add_argument('--no-browser', action='store_true')
    p.set_defaults(fn=cmd_launch)

    p = sub.add_parser('sim', help='PLC gia lap FINS/UDP')
    p.add_argument('cxt')
    p.add_argument('--host', default='127.0.0.1')
    p.add_argument('--port', type=int, default=9600)
    p.add_argument('--no-activity', action='store_true')
    p.set_defaults(fn=cmd_sim)

    for name, fn in (('snap', cmd_snap), ('events', cmd_events)):
        p = sub.add_parser(name)
        p.add_argument('--url', default=DEFAULT_URL)
        p.add_argument('--grep')
        if name == 'snap':
            p.add_argument('--cat', help='nhom, vd input,output,bit_status')
            p.add_argument('--nonzero', action='store_true', help='chi hien bit ON / thanh ghi khac 0')
            p.add_argument('--changed', type=float, help='chi hien dia chi doi trong N giay gan day')
        else:
            p.add_argument('--last', type=int, default=60)
        p.set_defaults(fn=fn)

    p = sub.add_parser('read', help='doc 1 lan')
    p.add_argument('addrs', nargs='+')
    p.add_argument('--ip')
    p.add_argument('--cxt', help='lay IP va comment tu file .cxt')
    add_conn(p)
    p.set_defaults(fn=cmd_read)

    p = sub.add_parser('ping', help='kiem tra ket noi')
    p.add_argument('--ip')
    add_conn(p)
    p.set_defaults(fn=cmd_ping)

    a = ap.parse_args(argv)
    if a.cmd == 'read' and not (a.ip or a.cxt or a.usb):
        ap.error('read can --ip, --usb hoac --cxt')
    if a.cmd == 'ping' and not (a.ip or a.usb):
        ap.error('ping can --ip hoac --usb')
    return a.fn(a)


if __name__ == '__main__':
    sys.exit(main())
