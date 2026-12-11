"""Ke hoach doc, vong poll, luu gia tri + lich su thay doi, ghi file live/ cho Claude doc.

live/<project>/events.log         moi thay doi (+ khoi GIA TRI BAN DAU moi lan ket noi PLC)
live/<project>/history/*.csv      toan bo gia tri, ghi dinh ky (HistoryCsv)
"""
import collections
import csv
import datetime
import json
import math
import os
import threading
import time

from . import addr as A
from .fins import FinsError, FinsTimeout

NOISY_CHANGES = 12      # doi qua so lan nay trong NOISY_WINDOW giay -> tam an khoi log
NOISY_WINDOW = 5.0
NOISY_HOLD = 30.0


def merge_ranges(nums, max_gap, max_len):
    """[1,2,3,10,11,40] -> [(1,11),(40,1)] (start, count) gop khi cach nhau <= max_gap."""
    out = []
    for n in sorted(set(nums)):
        if out:
            s, c = out[-1]
            if n - (s + c) <= max_gap and n - s + 1 <= max_len:
                out[-1] = (s, n - s + 1)
                continue
        out.append((n, 1))
    return out


class ReadPlan:
    """Gom moi dia chi can doc thanh it lenh FINS nhat."""

    def __init__(self, entries, max_gap=24, max_len=200):
        words = collections.defaultdict(set)
        tc = {'T': set(), 'C': set()}
        for e in entries:
            a = e.addr
            if a.area in tc:
                tc[a.area].add(a.word)
            elif a.area in A.WORD_AREA:
                words[a.area].add(a.word)
                if e.dword:
                    words[a.area].add(a.word + 1)
        self.requests = []  # (label, area_code, start, count, item_size, key_fn)
        for area, nums in sorted(words.items(), key=lambda kv: A.AREA_ORDER[kv[0]]):
            for s, c in merge_ranges(nums, max_gap, max_len):
                self.requests.append(('%s%d+%d' % (area, s, c), A.WORD_AREA[area], s, c, 2, ('W', area)))
        for area, nums in tc.items():
            base = A.COUNTER_BASE if area == 'C' else 0
            for s, c in merge_ranges(nums, max_gap, max_len):
                self.requests.append(('%s%d+%d PV' % (area, s, c), A.TC_PV, base + s, c, 2, ('PV', area)))
                self.requests.append(('%s%d+%d co' % (area, s, c), A.TC_FLAG, base + s, c, 1, ('F', area)))

    def execute(self, client):
        """-> (raw dict, errors). raw: ('W',area,word)->int, ('PV',T,n)->int, ('F',T,n)->int"""
        raw, errors = {}, []
        for label, code, start, count, size, (kind, area) in self.requests:
            base = A.COUNTER_BASE if (kind in ('PV', 'F') and area == 'C') else 0
            try:
                vals = client.read(code, start, count, item_size=size)
            except FinsError as e:
                errors.append('%s: %s' % (label, e))
                continue
            for i, v in enumerate(vals):
                raw[(kind, area, start - base + i)] = v
        return raw, errors


def decode(entries, raw, timer_bcd=True):
    """Gia tri moi entry tu du lieu doc duoc. Timer/counter -> [co, PV]."""
    out = {}
    for e in entries:
        a = e.addr
        if a.area in ('T', 'C'):
            f, pv = raw.get(('F', a.area, a.word)), raw.get(('PV', a.area, a.word))
            if f is None and pv is None:
                continue
            if pv is not None and timer_bcd:
                d = A.bcd_to_int(pv)
                pv = d if d is not None else pv
            out[e.key] = [1 if f else 0, pv]
            continue
        w = raw.get(('W', a.area, a.word))
        if w is None:
            continue
        if a.is_bit:
            out[e.key] = (w >> a.bit) & 1
        elif e.dword:
            hi = raw.get(('W', a.area, a.word + 1))
            out[e.key] = w if hi is None else (hi << 16) | w
        else:
            out[e.key] = w
    return out


def now_str(ts=None):
    return datetime.datetime.fromtimestamp(ts or time.time()).strftime('%H:%M:%S.%f')[:-3]


class Store:
    def __init__(self, meta, max_events=20000):
        self.meta = meta
        self.kinds = {m['key']: m['kind'] for m in meta['entries']}
        self.lock = threading.Lock()
        self.values, self.changed = {}, {}
        self.events = collections.deque(maxlen=max_events)
        self.seq = 0
        self.connected = False
        self.last_ok = 0.0
        self.cycle_ms = 0
        self.errors = []
        self.plc = {}
        self._hist = collections.defaultdict(collections.deque)
        self._muted = {}
        self.listeners = []

    def _event(self, ts, key, old, new, note=''):
        self.seq += 1
        ev = {'seq': self.seq, 'ts': ts, 'key': key, 'old': old, 'new': new, 'note': note}
        self.events.append(ev)
        for fn in self.listeners:
            fn(ev)

    def system_event(self, note):
        with self.lock:
            self._event(time.time(), '*', None, None, note)

    def update(self, vals, ts):
        with self.lock:
            for k, v in vals.items():
                old = self.values.get(k)
                self.values[k] = v
                if old is None:
                    self.changed[k] = ts
                    continue
                if v == old:
                    continue
                self.changed[k] = ts
                if self.kinds.get(k) in ('timer', 'counter'):
                    if old[0] == v[0]:
                        continue  # chi log khi co hoan thanh doi, PV doi lien tuc
                    old, v = old[0], v[0]
                if self._noisy(k, ts):
                    continue
                self._event(ts, k, old, v)

    def _noisy(self, k, ts):
        until = self._muted.get(k)
        if until and ts < until:
            return True
        h = self._hist[k]
        h.append(ts)
        while h and ts - h[0] > NOISY_WINDOW:
            h.popleft()
        if len(h) > NOISY_CHANGES:
            self._muted[k] = ts + NOISY_HOLD
            h.clear()
            self._event(ts, k, None, None, 'doi lien tuc, an khoi log %ds (gia tri van cap nhat)' % NOISY_HOLD)
            return True
        return False

    def snapshot(self):
        with self.lock:
            return {
                'time': time.time(), 'seq': self.seq, 'connected': self.connected,
                'last_ok': self.last_ok, 'cycle_ms': self.cycle_ms,
                'errors': list(self.errors), 'plc': dict(self.plc),
                'values': {k: [v, self.changed.get(k, 0)] for k, v in self.values.items()},
            }

    def events_after(self, seq, limit=500):
        with self.lock:
            evs = [e for e in self.events if e['seq'] > seq]
        return evs[-limit:]


def fmt_value(kind, v, dword=False):
    if v is None:
        return '-'
    if kind in ('timer', 'counter'):
        return '%s PV=%s' % ('ON ' if v[0] else 'off', v[1])
    if kind == 'bit':
        return str(v)
    if dword:
        return '%d (0x%08X)' % (v, v)
    return '%d (0x%04X)' % (v, v)


def plain_value(kind, v):
    """Gia tri ngan gon, cung kieu voi dong thay doi trong events.log: bit/word -> so, timer -> '1 PV=50'."""
    if v is None:
        return '-'
    if kind in ('timer', 'counter'):
        return '%s PV=%s' % (v[0], '-' if v[1] is None else v[1])
    return str(v)


class LiveFiles:
    """Ghi live/<project>/: meta.json, snapshot.json, snapshot.txt, events.log (ASCII)."""

    def __init__(self, root, meta):
        self.dir = os.path.join(root, meta['slug'])
        os.makedirs(self.dir, exist_ok=True)
        self.meta = meta
        self.by_key = {m['key']: m for m in meta['entries']}
        self._write_json('meta.json', meta)
        self.events = open(os.path.join(self.dir, 'events.log'), 'a', encoding='ascii', errors='backslashreplace',
                           newline='\r\n')
        self.events.write('\n===== %s bat dau theo doi %s (PLC %s) =====\n'
                          % (datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), meta['project'], meta['plc_ip']))
        self.events.flush()

    def _write_json(self, name, obj):
        tmp = os.path.join(self.dir, name + '.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(obj, f, ensure_ascii=True, indent=1)
        os.replace(tmp, os.path.join(self.dir, name))

    def on_event(self, ev):
        m = self.by_key.get(ev['key'], {})
        if ev['key'] == '*':
            line = '%s  *** %s' % (now_str(ev['ts']), ev['note'])
        elif ev['note']:
            line = '%s  %-10s %s' % (now_str(ev['ts']), ev['key'], ev['note'])
        else:
            line = '%s  %-10s %s -> %s  | %s' % (now_str(ev['ts']), ev['key'], ev['old'], ev['new'],
                                                (m.get('comment') or '')[:70])
        self.events.write(line + '\n')
        self.events.flush()

    def write_baseline(self, snap, reason):
        """Ghi gia tri hien tai cua MOI dia chi vao events.log: moc de doi chieu cac dong thay doi sau do.

        Dong '<gio>  W15.01     = 0  | comment' (dau '=') la gia tri ban dau, dong '... 0 -> 1' la thay doi.
        """
        ts = now_str(snap['last_ok'] or snap['time'])
        entries = self.meta['entries']
        out = ['%s  === GIA TRI BAN DAU: %s (%d dia chi) ===' % (ts, reason, len(entries))]
        for m in entries:
            v = snap['values'].get(m['key'], [None, 0])[0]
            out.append('%s  %-10s = %s  | %s' % (ts, m['key'], plain_value(m['kind'], v),
                                                (m.get('comment') or '')[:70]))
        out.append('%s  === het gia tri ban dau ===' % ts)
        self.events.write('\n'.join(out) + '\n')
        self.events.flush()

    def write_snapshot(self, snap):
        self._write_json('snapshot.json', snap)
        lines = ['SNAPSHOT %s  ket noi=%s  chu ky=%dms  PLC=%s'
                 % (datetime.datetime.fromtimestamp(snap['time']).strftime('%Y-%m-%d %H:%M:%S'),
                    'OK' if snap['connected'] else 'MAT', snap['cycle_ms'],
                    snap['plc'].get('mode', '?'))]
        for e in snap['errors']:
            lines.append('LOI DOC: ' + e)
        cats = collections.OrderedDict((c, []) for c, _ in self.meta['categories'])
        for m in self.meta['entries']:
            cats.setdefault(m['cat'], []).append(m)
        labels = dict(self.meta['categories'])
        for cat, items in cats.items():
            if not items:
                continue
            lines.append('')
            lines.append('== %s (%d) ==' % (labels.get(cat, cat), len(items)))
            for m in items:
                v, ts = snap['values'].get(m['key'], [None, 0])
                lines.append('%-10s %-22s %-12s %s' % (m['key'], fmt_value(m['kind'], v, m['dword']),
                                                       now_str(ts) if ts else '', (m['comment'] or '')[:80]))
        with open(os.path.join(self.dir, 'snapshot.txt.tmp'), 'w', encoding='ascii', errors='backslashreplace',
                  newline='\r\n') as f:
            f.write('\n'.join(lines) + '\n')
        os.replace(os.path.join(self.dir, 'snapshot.txt.tmp'), os.path.join(self.dir, 'snapshot.txt'))


def csv_name(key):
    """Ten cot CSV. Dia chi CIO them tien to 'CIO' vi Excel doi tieu de '0.00' thanh so 0, '100.10' thanh 100.1."""
    return 'CIO' + key if key[:1].isdigit() else key


class HistoryCsv:
    """Ghi dinh ky gia tri cua MOI dia chi ra live/<project>/history/history_YYYYMMDD_HHMMSS.csv.

    Moi dong = 1 lan doc PLC, moi cot = 1 dia chi theo thu tu trong meta (timer/counter: cot co hoan thanh
    + cot <ten>_PV). File moi khi bat dau phien (cot co the khac giua cac ban .cxt) va khi sang ngay moi.
    Chi ghi khi dang ket noi PLC; o trong = khong doc duoc dia chi do.
    """

    def __init__(self, live_dir, meta, every=1.0):
        self.dir = os.path.join(live_dir, 'history')
        self.every = every
        self.entries = [(m['key'], m['kind'] in ('timer', 'counter')) for m in meta['entries']]
        self.header = ['thoi_gian']
        for k, tc in self.entries:
            name = csv_name(k)
            self.header += [name, name + '_PV'] if tc else [name]
        self.f = self.w = None
        self.path = None
        self.day = None
        self.slot = None
        self.last_read = None
        self.rows = 0
        self.error = ''

    def due(self, connected, last_ok):
        """Da sang khung `every` giay moi chua (bam theo dong ho, khong troi theo chu ky doc)."""
        return bool(connected and last_ok) and math.floor(last_ok / self.every) != self.slot

    def write(self, snap):
        """Ghi 1 dong tu snapshot. Bo qua neu mat ket noi hoac lan doc nay da ghi roi. Loi file -> self.error."""
        ts = snap['last_ok']
        if not snap['connected'] or not ts or ts == self.last_read:
            return False
        self.slot = math.floor(ts / self.every)
        self.last_read = ts
        dt = datetime.datetime.fromtimestamp(ts)
        row = [dt.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]]
        values = snap['values']
        for k, tc in self.entries:
            v = values.get(k, [None, 0])[0]
            if tc:
                row += ['', ''] if v is None else [v[0], '' if v[1] is None else v[1]]
            else:
                row.append('' if v is None else v)
        try:
            if dt.strftime('%Y%m%d') != self.day:
                self._open(dt)
            self.w.writerow(row)
            self.f.flush()
        except OSError as e:
            self.error = str(e)
            return False
        self.error = ''
        self.rows += 1
        return True

    def _open(self, dt):
        self.close()
        os.makedirs(self.dir, exist_ok=True)
        base = os.path.join(self.dir, 'history_%s' % dt.strftime('%Y%m%d_%H%M%S'))
        path, i = base + '.csv', 1
        while os.path.exists(path):
            i += 1
            path = '%s_%d.csv' % (base, i)
        f = open(path, 'w', newline='', encoding='ascii', errors='backslashreplace')
        self.f, self.w, self.path = f, csv.writer(f), path
        self.w.writerow(self.header)
        self.day = dt.strftime('%Y%m%d')

    def close(self):
        if self.f:
            try:
                self.f.close()
            except OSError:
                pass
        self.f = self.w = None


class Poller:
    def __init__(self, client, plan, entries, store, interval=0.2, timer_bcd=True, status_every=2.0):
        self.client, self.plan, self.entries, self.store = client, plan, entries, store
        self.interval, self.timer_bcd, self.status_every = interval, timer_bcd, status_every
        self.stop_flag = threading.Event()
        self._last_status = 0.0

    def poll_once(self):
        t0 = time.monotonic()
        raw, errors = self.plan.execute(self.client)
        vals = decode(self.entries, raw, self.timer_bcd)
        ts = time.time()
        self.store.update(vals, ts)
        with self.store.lock:
            self.store.errors = errors
            self.store.cycle_ms = int((time.monotonic() - t0) * 1000)
            self.store.last_ok = ts
        if ts - self._last_status > self.status_every:
            self._last_status = ts
            try:
                st = self.client.controller_status()
                with self.store.lock:
                    old = self.store.plc.get('mode')
                    self.store.plc.update(st)
                if old and old != st.get('mode'):
                    self.store.system_event('PLC doi che do %s -> %s' % (old, st.get('mode')))
            except FinsError:
                pass
        return vals, errors

    def run(self, on_tick=None, on_connect=None):
        """on_connect(): goi sau moi lan ket noi PLC thanh cong (lan dau va moi lan ket noi lai)."""
        while not self.stop_flag.is_set():
            t0 = time.monotonic()
            just_connected = False
            try:
                self.poll_once()
                if not self.store.connected:
                    self.store.connected = True
                    self.store.system_event('KET NOI PLC OK')
                    just_connected = True
            except (FinsTimeout, OSError) as e:
                if self.store.connected or not self.store.events:
                    self.store.system_event('MAT KET NOI: %s' % e)
                self.store.connected = False
                self.stop_flag.wait(1.0)
            if just_connected and on_connect:
                on_connect()  # ngoai try: loi ghi file khong bi bao nham la mat ket noi PLC
            if on_tick:
                on_tick()
            self.stop_flag.wait(max(0.0, self.interval - (time.monotonic() - t0)))
