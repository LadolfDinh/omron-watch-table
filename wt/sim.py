"""PLC gia lap FINS/UDP de test va demo khi khong co PLC that.

Tra loi 0101 (doc vung nho), 0501, 0601; lenh khac -> 0x0401; vung la -> 0x1101.
Che do --activity: lat ngau nhien dau vao, chay timer, doi thanh ghi de giao dien co thay doi.
"""
import random
import socket
import struct
import threading
import time

from . import addr as A

WORD_CODES = {v: k for k, v in A.WORD_AREA.items()}


class SimPlc:
    def __init__(self, host='127.0.0.1', port=9600, model='CP2E-N30 (SIM)'):
        self.mem = {code: {} for code in list(WORD_CODES) + [A.TC_PV, A.TC_FLAG]}
        self.model = model
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if hasattr(socket, 'SIO_UDP_CONNRESET'):
            self.sock.ioctl(socket.SIO_UDP_CONNRESET, False)
        self.sock.bind((host, port))
        self.sock.settimeout(0.2)
        self.port = self.sock.getsockname()[1]
        self.stop_flag = threading.Event()
        self.served = 0

    # ---- truy cap bo nho gia lap ----
    def set_word(self, area, word, value):
        with self.lock:
            self.mem[A.WORD_AREA[area]][word] = value & 0xFFFF

    def set_bit(self, area, word, bit, on):
        with self.lock:
            m = self.mem[A.WORD_AREA[area]]
            v = m.get(word, 0)
            m[word] = (v | (1 << bit)) if on else (v & ~(1 << bit))

    def set_timer(self, area, num, done, pv):
        base = A.COUNTER_BASE if area == 'C' else 0
        with self.lock:
            self.mem[A.TC_FLAG][base + num] = 1 if done else 0
            self.mem[A.TC_PV][base + num] = pv & 0xFFFF

    # ---- FINS ----
    def _reply(self, cmd, code, payload=b''):
        hdr = bytes([0xC0, 0x00, 0x02, cmd[6], cmd[7], cmd[8], cmd[3], cmd[4], cmd[5], cmd[9]])
        return hdr + cmd[10:12] + struct.pack('>H', code) + payload

    def handle(self, cmd):
        if len(cmd) < 12:
            return None
        mrc, src = cmd[10], cmd[11]
        if (mrc, src) == (0x01, 0x01) and len(cmd) >= 18:
            area = cmd[12]
            start, bit, count = struct.unpack('>HBH', cmd[13:18])
            if area not in self.mem:
                return self._reply(cmd, 0x1101)
            with self.lock:
                m = self.mem[area]
                vals = [m.get(start + i, 0) for i in range(count)]
            if area == A.TC_FLAG:
                return self._reply(cmd, 0, bytes(1 if v else 0 for v in vals))
            return self._reply(cmd, 0, struct.pack('>%dH' % count, *vals))
        if (mrc, src) == (0x05, 0x01):
            return self._reply(cmd, 0, self.model.encode('ascii').ljust(20, b'\0') + b'SIM 1.0'.ljust(20, b'\0'))
        if (mrc, src) == (0x06, 0x01):
            return self._reply(cmd, 0, bytes([0x01, 0x04]) + b'\0' * 24)
        return self._reply(cmd, 0x0401)

    def serve_forever(self):
        while not self.stop_flag.is_set():
            try:
                data, peer = self.sock.recvfrom(4096)
            except (socket.timeout, ConnectionResetError):
                continue
            except OSError:
                break
            resp = self.handle(data)
            if resp:
                self.served += 1
                self.sock.sendto(resp, peer)

    def start(self):
        t = threading.Thread(target=self.serve_forever, daemon=True)
        t.start()
        return t

    def stop(self):
        self.stop_flag.set()
        self.sock.close()

    # ---- hoat dong gia lap ----
    def activity(self, entries, period=0.5, seed=None):
        rnd = random.Random(seed)
        inputs = [e.addr for e in entries if e.category == 'input']
        bits = [e.addr for e in entries if e.category in ('bit_status', 'bit_external', 'output')]
        regs = [e.addr for e in entries if e.category in ('reg_status', 'reg_in', 'reg_out')]
        timers = [e for e in entries if e.kind in ('timer', 'counter')]
        # dau vao an toan (dung khan, bao ve) mac dinh ON = binh thuong
        for a in inputs[:4]:
            self.set_bit(a.area, a.word, a.bit, True)
        tick = 0
        while not self.stop_flag.is_set():
            tick += 1
            if inputs and tick % 4 == 0:
                a = rnd.choice(inputs[4:] or inputs)
                self.set_bit(a.area, a.word, a.bit, rnd.random() < 0.5)
            if bits and tick % 2 == 0:
                a = rnd.choice(bits)
                self.set_bit(a.area, a.word, a.bit, rnd.random() < 0.5)
            if regs and tick % 6 == 0:
                a = rnd.choice(regs)
                self.set_word(a.area, a.word, rnd.choice([0, 1, 2, 3, 10, 20, 102, 201, 202]))
            for e in timers[:6]:
                base = A.COUNTER_BASE if e.addr.area == 'C' else 0
                cur = A.bcd_to_int(self.mem[A.TC_PV].get(base + e.addr.word, 0)) or 0
                nxt = cur - 1 if cur > 0 else 50
                self.set_timer(e.addr.area, e.addr.word, nxt == 0, int(str(nxt), 16))
            self.stop_flag.wait(period)
