"""Test: python -m unittest discover -s tests -v   (chay trong thu muc goc repo)"""
import os
import socket
import sys
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)

from wt import addr as A, catalog as C, cxt, fins, poller as P  # noqa: E402
from wt.sim import SimPlc  # noqa: E402

VI_DU = os.path.join(APP, 'examples', 'vi_du.cxt')


class TestAddr(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(A.parse('0.05'), A.Addr('CIO', 0, 5))
        self.assertEqual(A.parse('W15.01'), A.Addr('W', 15, 1))
        self.assertEqual(A.parse('H10.00').key, 'H10.00')
        self.assertEqual(A.parse('D600'), A.Addr('D', 600))
        self.assertEqual(A.parse('T007').key, 'T007')
        self.assertEqual(A.parse('C50').key, 'C050')
        self.assertEqual(A.parse('100.02').key, '100.02')
        for bad in ('&10', '#0050', 'TR0', 'P_On', 'P_First_Cycle', 'W1.16'):
            self.assertIsNone(A.parse(bad), bad)

    def test_values(self):
        self.assertEqual(A.bcd_to_int(0x0050), 50)
        self.assertIsNone(A.bcd_to_int(0x00FA))
        self.assertTrue(A.is_zero_constant('&0'))
        self.assertTrue(A.is_zero_constant('#0000'))
        self.assertFalse(A.is_zero_constant('&10'))


class TestFinsFrame(unittest.TestCase):
    def test_read_frame(self):
        frame = fins.build_header(1, 2, 1) + fins.build_read(0x82, 100, 0, 10)
        self.assertEqual(frame.hex(' '), '80 00 02 00 01 00 00 02 00 01 01 01 82 00 64 00 00 0a')

    def test_parse_response(self):
        resp = bytes([0xC0, 0, 2, 0, 2, 0, 0, 1, 0, 7, 1, 1, 0x00, 0x40, 0x12, 0x34])
        code, payload = fins.parse_response(resp, 7, 1, 1)
        self.assertEqual(code, 0)            # co 0x40 (loi CPU nhe) khong phai loi lenh
        self.assertEqual(payload, b'\x12\x34')
        self.assertIsNone(fins.parse_response(resp, 8, 1, 1))  # SID khac -> bo qua
        err = bytes([0xC0, 0, 2, 0, 2, 0, 0, 1, 0, 7, 1, 1, 0x11, 0x01])
        self.assertEqual(fins.parse_response(err, 7, 1, 1)[0], 0x1101)


class TestPlan(unittest.TestCase):
    def test_merge(self):
        self.assertEqual(P.merge_ranges([1, 2, 3, 10, 11, 40], 8, 200), [(1, 11), (40, 1)])
        self.assertEqual(P.merge_ranges(range(0, 500), 0, 200), [(0, 200), (200, 200), (400, 100)])


class TestCatalog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.prog = cxt.load(VI_DU)
        cls.cat = C.build(cls.prog)
        cls.e = cls.cat.by_key()

    def test_program(self):
        self.assertEqual(self.prog.ip, '192.168.250.1')
        self.assertEqual(self.prog.name, 'VI_DU_BANG_TAI')
        self.assertEqual(len(self.prog.rungs), 7)     # 8 rung - 1 rung rong cuoi section

    def test_categories(self):
        expect = {
            '0.00': 'input', '100.00': 'output', 'W1.00': 'bit_status', 'W6.11': 'bit_external',
            'D3': 'reg_status', 'D106': 'reg_in', 'D200': 'reg_out', 'W100': 'reg_out', 'T100': 'timer',
        }
        for k, cat in expect.items():
            self.assertEqual(self.e[k].category, cat, k)

    def test_details(self):
        self.assertEqual(self.e['T100'].sv, '#50')
        self.assertTrue(self.e['D106'].dword)       # dung voi MOVL / =L
        self.assertIn('dung khan cap', self.e['0.00'].comment)
        self.assertEqual(self.cat.unknown_instr, {})


class TestSimE2E(unittest.TestCase):
    def setUp(self):
        self.sim = SimPlc('127.0.0.1', 0)
        self.sim.start()
        self.client = fins.FinsUdpClient('127.0.0.1', self.sim.port, plc_node=1, local_node=2, timeout=0.5)

    def tearDown(self):
        self.client.close()
        self.sim.stop()

    def test_read_and_decode(self):
        self.sim.set_word('D', 600, 201)
        self.sim.set_bit('W', 15, 1, True)
        self.sim.set_bit('CIO', 100, 2, True)
        self.sim.set_word('D', 106, 0x5678)
        self.sim.set_word('D', 107, 0x1234)
        self.sim.set_timer('T', 100, False, 0x0023)
        keys = ['D600', 'W15.01', 'W15.00', '100.02', 'D106', 'T100']
        entries = []
        for k in keys:
            a = A.parse(k)
            kind = 'timer' if a.area == 'T' else 'bit' if a.is_bit else 'word'
            entries.append(C.Entry(k, a, kind, dword=(k == 'D106')))
        raw, errors = P.ReadPlan(entries).execute(self.client)
        self.assertEqual(errors, [])
        v = P.decode(entries, raw)
        self.assertEqual(v['D600'], 201)
        self.assertEqual(v['W15.01'], 1)
        self.assertEqual(v['W15.00'], 0)
        self.assertEqual(v['100.02'], 1)
        self.assertEqual(v['D106'], 0x12345678)
        self.assertEqual(v['T100'], [0, 23])

    def test_errors_and_status(self):
        with self.assertRaises(fins.FinsError) as cm:
            self.client.read(0x99, 0, 1)
        self.assertEqual(cm.exception.code, 0x1101)
        self.assertEqual(self.client.controller_status()['mode'], 'RUN')
        self.assertIn('SIM', self.client.controller_data()['model'])

    def test_timeout(self):
        c = fins.FinsUdpClient('127.0.0.1', 1, plc_node=1, local_node=2, timeout=0.1, retries=0)
        with self.assertRaises(fins.FinsTimeout):
            c.read(0x82, 0, 1)
        c.close()

    def test_full_program_poll(self):
        cat = C.build(cxt.load(VI_DU))
        meta = {'entries': [e.to_meta() for e in cat.entries]}
        store = P.Store(meta)
        pl = P.Poller(self.client, P.ReadPlan(cat.entries), cat.entries, store, interval=0.05)
        pl.poll_once()
        self.assertEqual(len(store.values), len(cat.entries))
        self.sim.set_bit('W', 1, 0, True)
        pl.poll_once()
        evs = [e for e in store.events if e['key'] == 'W1.00']
        self.assertEqual((evs[-1]['old'], evs[-1]['new']), (0, 1))
        connects = []
        t = threading.Thread(target=pl.run, kwargs={'on_connect': lambda: connects.append(store.connected)},
                             daemon=True)
        t.start()
        time.sleep(0.3)
        pl.stop_flag.set()
        t.join(2)
        self.assertTrue(store.connected)
        self.assertEqual(connects, [True])   # dung 1 lan, sau khi da danh dau ket noi


class FakeUsb(fins.FinsUsbClient):
    """Cong USB gia: tra loi bang SimPlc, cat goi 64 byte nhu USB that. script = cac loi gap phai truoc khi tra dung."""
    def __init__(self, sim, script=()):
        super().__init__(timeout=0.05)
        self.sim, self.script, self.rx = sim, list(script), b''

    def _write(self, data):
        resp = fins.toolbus_wrap(self.sim.handle(fins.toolbus_unwrap(bytearray(data))))
        how = self.script.pop(0) if self.script else ''
        if how == 'mat':
            resp = b''
        elif how == 'sai_sum':
            resp = resp[:-1] + bytes([resp[-1] ^ 0xFF])
        elif how == 'cut':
            resp = resp[:-3]
        self.rx = resp

    def _read(self, timeout):
        if not self.rx:
            raise socket.timeout('timed out')
        chunk, self.rx = self.rx[:64], self.rx[64:]
        return chunk


class TestUsb(unittest.TestCase):
    def setUp(self):
        self.sim = SimPlc('127.0.0.1', 0)      # chi dung handle(), khong chay UDP
        self.addCleanup(self.sim.stop)

    def test_frame(self):
        f = fins.toolbus_wrap(fins.build_header(0, 0, 0x69) + fins.build_read(0x82, 100, 0, 10))
        self.assertEqual(f.hex(' '), 'ab 00 14 80 00 02 00 00 00 00 00 00 69 01 01 82 00 64 00 00 0a 02 9c')
        # tra loi 0601 that cua CP2E-S60DR-A, them rac phia truoc va byte thua phia sau
        real = 'c0 00 02 00 00 00 00 00 00 02 06 01 00 00 01 02' + ' 00' * 8 + ' 20' * 16
        buf = bytearray(b'\x00\x11' + bytes.fromhex('ab 00 2a ' + real + ' 03 a3') + b'\xab')
        self.assertEqual(fins.toolbus_unwrap(buf), bytes.fromhex(real))
        self.assertEqual(buf, b'\xab')
        self.assertIsNone(fins.toolbus_unwrap(buf))

    def test_read(self):
        for i in range(200):
            self.sim.set_word('D', i, 0xAB00 + i)       # 0xAB trong du lieu khong duoc nham la dau khung
        c = FakeUsb(self.sim)
        self.assertEqual(c.read(0x82, 0, 450)[:201], [0xAB00 + i for i in range(200)] + [0])
        self.assertEqual(c.requests, 3)
        self.assertEqual(c.controller_status()['mode'], 'RUN')
        with self.assertRaises(fins.FinsError):
            c.read(0x99, 0, 1)

    def test_retry_and_timeout(self):
        self.sim.set_word('D', 5, 77)
        for how in ('mat', 'sai_sum', 'cut'):
            self.assertEqual(FakeUsb(self.sim, [how]).read(0x82, 5, 1), [77], how)
        with self.assertRaises(fins.FinsTimeout):
            FakeUsb(self.sim, ['mat', 'cut']).read(0x82, 5, 1)

    @unittest.skipUnless(sys.platform == 'win32', 'chi Windows')
    def test_no_port(self):
        c = fins.FinsUsbClient(timeout=0.05)
        c.PORT = r'\\.\OMR_KHONG_CO'
        with self.assertRaisesRegex(fins.FinsTimeout, 'khong thay PLC'):
            c.read(0x82, 0, 1)


class TestStore(unittest.TestCase):
    def test_noisy_suppression(self):
        store = P.Store({'entries': [{'key': 'D51', 'kind': 'word'}]})
        t = 1000.0
        for i in range(40):
            store.update({'D51': i}, t + i * 0.1)
        notes = [e for e in store.events if e['note']]
        self.assertEqual(len(notes), 1)
        self.assertLessEqual(len(store.events), P.NOISY_CHANGES + 1)
        self.assertEqual(store.values['D51'], 39)


class FakeClient:
    """Client FINS gia: down=True -> moi lenh doc bi timeout."""
    def __init__(self, word=0):
        self.down, self.word = False, word

    def read(self, area, start, count, bit=0, item_size=2):
        if self.down:
            raise fins.FinsTimeout('gia lap mat ket noi')
        return [self.word] * count

    def controller_status(self):
        return {'mode': 'RUN'}


class TestHistory(unittest.TestCase):
    META = {'slug': 'test', 'project': 'TEST', 'plc_ip': '127.0.0.1', 'categories': C.CATEGORIES, 'entries': [
        {'key': '0.00', 'kind': 'bit', 'cat': 'input', 'comment': 'IN dung khan cap', 'dword': False},
        {'key': '100.10', 'kind': 'bit', 'cat': 'output', 'comment': '', 'dword': False},
        {'key': 'W15.01', 'kind': 'bit', 'cat': 'bit_status', 'comment': 'Co loi', 'dword': False},
        {'key': 'D106', 'kind': 'word', 'cat': 'reg_in', 'comment': 'UID', 'dword': True},
        {'key': 'D600', 'kind': 'word', 'cat': 'reg_status', 'comment': '', 'dword': False},
        {'key': 'T100', 'kind': 'timer', 'cat': 'timer', 'comment': '', 'dword': False},
    ]}

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    @staticmethod
    def snap(ts, connected=True, **vals):
        v = {'0.00': 1, '100.10': 0, 'W15.01': 0, 'D106': 0x12345678, 'D600': 201, 'T100': [0, 23]}
        v.update({k.replace('_', '.'): x for k, x in vals.items()})
        return {'time': ts, 'last_ok': ts, 'connected': connected, 'cycle_ms': 5, 'errors': [], 'plc': {},
                'values': {k: [x, ts] for k, x in v.items() if x is not None}}

    def test_baseline_in_events_log(self):
        files = P.LiveFiles(self.tmp.name, self.META)
        files.write_baseline(self.snap(1000.0, W15_01=None), 'ket noi PLC')
        files.events.close()
        with open(os.path.join(files.dir, 'events.log'), encoding='ascii') as f:
            lines = [ln.rstrip('\n') for ln in f if ln.strip()]
        self.assertIn('=== GIA TRI BAN DAU: ket noi PLC (6 dia chi) ===', lines[1])
        body = lines[2:-1]
        self.assertEqual(len(body), 6)
        self.assertRegex(body[0], r'^\S+  0\.00 += 1  \| IN dung khan cap$')
        self.assertIn('W15.01     = -', body[2])            # khong doc duoc -> '-'
        self.assertIn('D106       = %d' % 0x12345678, body[3])
        self.assertIn('T100       = 0 PV=23', body[5])
        self.assertIn('=== het gia tri ban dau ===', lines[-1])

    def test_csv_rows(self):
        import csv
        import datetime
        h = P.HistoryCsv(os.path.join(self.tmp.name, 'p'), self.META, every=1.0)
        self.assertEqual(h.header, ['thoi_gian', 'CIO0.00', 'CIO100.10', 'W15.01', 'D106', 'D600', 'T100', 'T100_PV'])
        t0 = datetime.datetime(2026, 12, 2, 23, 59, 58).timestamp()
        self.assertTrue(h.write(self.snap(t0)))                 # ghi ngay khi ket noi
        self.assertFalse(h.write(self.snap(t0)))                # cung 1 lan doc -> khong ghi lai
        self.assertFalse(h.due(True, t0 + 0.6))                 # cung khung 1 s
        self.assertFalse(h.due(False, t0 + 1.2))                # mat ket noi -> khong ghi
        self.assertFalse(h.write(self.snap(t0 + 1.2, connected=False)))
        self.assertTrue(h.due(True, t0 + 1.2))
        self.assertTrue(h.write(self.snap(t0 + 1.2, D600=202, T100=[1, 0], W15_01=None)))
        first = h.path
        self.assertTrue(h.write(self.snap(t0 + 2.1)))           # sang ngay moi -> file moi
        h.close()
        self.assertNotEqual(first, h.path)
        self.assertTrue(os.path.basename(h.path).startswith('history_20261203_000000'))
        with open(first, newline='', encoding='ascii') as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], h.header)
        self.assertEqual(rows[1], ['2026-12-02 23:59:58.000', '1', '0', '0', str(0x12345678), '201', '0', '23'])
        self.assertEqual(rows[2][1:], ['1', '0', '', str(0x12345678), '202', '1', '0'])
        self.assertEqual(len(rows), 3)
        with open(h.path, newline='', encoding='ascii') as f:
            self.assertEqual(len(list(csv.reader(f))), 2)       # tieu de + 1 dong
        self.assertEqual(h.rows, 3)

    def test_csv_write_error_does_not_raise(self):
        blocker = os.path.join(self.tmp.name, 'p')
        open(blocker, 'w').close()                      # 'p' la file -> khong tao duoc p/history/
        h = P.HistoryCsv(blocker, self.META, every=1.0)
        self.assertFalse(h.write(self.snap(1000.0)))
        self.assertTrue(h.error)
        os.remove(blocker)                              # het loi -> chu ky sau ghi duoc
        self.assertTrue(h.write(self.snap(1001.0)))
        self.assertEqual(h.error, '')
        h.close()

    def test_on_connect_after_reconnect(self):
        client = FakeClient(word=7)
        entries = [C.Entry('D600', A.parse('D600'), 'word')]
        store = P.Store({'entries': [{'key': 'D600', 'kind': 'word'}]})
        pl = P.Poller(client, P.ReadPlan(entries), entries, store, interval=0.01)
        connects = []

        def tick():
            if len(connects) == 1 and store.connected:
                client.down = True        # lan doc sau bi timeout
            elif not store.connected:
                client.down = False       # PLC tra loi lai
            if len(connects) == 2:
                pl.stop_flag.set()
        t = threading.Thread(target=pl.run, args=(tick, lambda: connects.append(store.values.get('D600'))),
                             daemon=True)
        t.start()
        t.join(5)
        pl.stop_flag.set()
        self.assertEqual(connects, [7, 7])       # gia tri da co san khi goi on_connect
        notes = [e['note'].split(':')[0] for e in store.events if e['key'] == '*']
        self.assertEqual(notes, ['KET NOI PLC OK', 'MAT KET NOI', 'KET NOI PLC OK'])


class TestLauncher(unittest.TestCase):
    def test_find_programs_skips_old_and_originals(self):
        import watch
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            for rel in ('v1/plc.cxt', 'v1/old/plc.cxt', '00_original/plc.cxt'):
                os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
                with open(os.path.join(d, rel), 'w') as f:
                    f.write('Config:="[DEV]DEV:CP2E-S;[NET]NET:SYNCUSB;";')
            progs = watch.find_programs(d)
            self.assertEqual([os.path.relpath(p, d).replace('\\', '/') for p in progs], ['v1/plc.cxt'])
            self.assertEqual(watch.cxt_conn(progs[0]), 'USB')
            self.assertTrue(cxt.load(progs[0]).usb)
        self.assertEqual(watch.cxt_conn(VI_DU), '192.168.250.1')
        self.assertFalse(cxt.load(VI_DU).usb)

    def test_web_port_not_shared(self):
        from wt import web
        s1 = web.serve(P.Store({'entries': []}), {}, '127.0.0.1', 0)
        try:
            with self.assertRaises(OSError):
                web.serve(P.Store({'entries': []}), {}, '127.0.0.1', s1.server_address[1])
        finally:
            s1.shutdown()
            s1.server_close()


if __name__ == '__main__':
    unittest.main()
