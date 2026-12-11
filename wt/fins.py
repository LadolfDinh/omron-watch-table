"""FINS client cho Omron CP2E qua mang (UDP) hoac cap USB - CHI DOC.

Khung lenh: ICF RSV GCT DNA DA1 DA2 SNA SA1 SA2 SID MRC SRC [tham so]
  ICF=0x80 (lenh, can tra loi), GCT=0x02, DNA/SNA=0 (mang cuc bo), DA2/SA2=0 (CPU)
  DA1 = node FINS cua PLC (mac dinh = octet cuoi IP PLC)
  SA1 = node FINS cua may nay (mac dinh = octet cuoi IP may nay, phai khac SCADA)
Lenh dung: 0101 Memory Area Read, 0501 Controller Data Read, 0601 Controller Status Read.
Khong co lenh ghi nao trong module nay (co chu y).

USB: cung khung FINS o tren (moi node = 0), boc trong khung Toolbus AB + do dai (2) + FINS + checksum (2),
doc/ghi qua cong \\\\.\\OMR0 cua driver Omron (driver di kem CX-Programmer). Omron khong cong bo khung nay; da thu voi
CP2E-S60DR-A v1.07 (2026-12-11).
"""
import socket
import struct
import time

END_CODES = {
    0x0101: 'local node khong co trong mang',
    0x0105: 'loi cai dat dia chi node',
    0x0201: 'node dich khong co trong mang',
    0x0202: 'unit dich khong ton tai',
    0x0205: 'het thoi gian cho tra loi (PLC)',
    0x0401: 'lenh khong ho tro',
    0x1001: 'lenh qua dai',
    0x1002: 'lenh qua ngan',
    0x1101: 'khong co vung nho nay',
    0x1103: 'dia chi ngoai pham vi',
    0x1104: 'vuot dia chi cuoi vung nho',
    0x110B: 'tra loi qua dai (giam so word moi lan doc)',
    0x2002: 'bi bao ve',
}
MODES = {0x00: 'PROGRAM', 0x02: 'MONITOR', 0x04: 'RUN'}
MAX_WORDS = 200


class FinsError(Exception):
    def __init__(self, code, what=''):
        self.code = code
        super().__init__('FINS 0x%04X: %s%s' % (code, END_CODES.get(code, 'loi khac'), (' (%s)' % what) if what else ''))


class FinsTimeout(Exception):
    pass


def local_ip_for(target_ip):
    """IP cua card mang dung de toi PLC (khong gui goi tin nao)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((target_ip, 9600))
        return s.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        s.close()


def build_header(da1, sa1, sid, dna=0, da2=0, sna=0, sa2=0):
    return bytes([0x80, 0x00, 0x02, dna, da1 & 0xFF, da2, sna, sa1 & 0xFF, sa2, sid & 0xFF])


def build_read(area, start, bit, count):
    return bytes([0x01, 0x01, area]) + struct.pack('>HBH', start, bit, count)


def parse_response(data, sid, mrc, src):
    """-> (end_code, payload). Tra None neu khong phai tra loi cua lenh nay."""
    if len(data) < 14 or not data[0] & 0x40:
        return None
    if data[9] != sid or data[10] != mrc or data[11] != src:
        return None
    code = ((data[12] & 0x7F) << 8) | (data[13] & 0x3F)
    return code, data[14:]


def toolbus_wrap(fins):
    f = b'\xab' + struct.pack('>H', len(fins) + 2) + fins
    return f + struct.pack('>H', sum(f) & 0xFFFF)


def toolbus_unwrap(buf):
    """Lay 1 khung ra khoi bytearray buf. -> goi FINS, b'' neu sai checksum, None neu chua du byte."""
    i = buf.find(b'\xab')
    del buf[:i if i >= 0 else len(buf)]
    if len(buf) < 3:
        return None
    n = 3 + struct.unpack('>H', buf[1:3])[0]
    if len(buf) < n:
        return None
    f = bytes(buf[:n])
    del buf[:n]
    ok = n >= 5 and sum(f[:-2]) & 0xFFFF == struct.unpack('>H', f[-2:])[0]
    return f[3:-2] if ok else b''


class FinsClient:
    """Phan chung; lop con lo duong truyen: _send(frame), _recv() -> bytes hoac socket.timeout, desc."""
    plc_node = local_node = sid = requests = 0

    def command(self, mrc, src, params=b''):
        last = None
        for _ in range(self.retries + 1):
            self.sid = (self.sid + 1) & 0xFF
            frame = build_header(self.plc_node, self.local_node, self.sid) + bytes([mrc, src]) + params
            self.requests += 1
            try:
                self._send(frame)
                while True:
                    r = parse_response(self._recv(), self.sid, mrc, src)
                    if r is not None:
                        return r
            except (socket.timeout, ConnectionResetError) as e:
                last = e
        raise FinsTimeout('PLC %s khong tra loi: %s' % (self.desc, last))

    def read(self, area, start, count, bit=0, item_size=2):
        """Doc `count` phan tu. item_size=2 cho word/PV, 1 cho co timer/counter."""
        out = []
        while count > 0:
            n = min(count, MAX_WORDS)
            code, payload = self.command(0x01, 0x01, build_read(area, start, bit, n)[2:])
            if code:
                raise FinsError(code, 'vung 0x%02X tu %d, %d phan tu' % (area, start, n))
            if item_size == 2:
                out.extend(struct.unpack('>%dH' % n, payload[:2 * n]))
            else:
                out.extend(payload[:n])
            start += n
            count -= n
        return out

    def controller_data(self):
        code, p = self.command(0x05, 0x01)
        if code:
            raise FinsError(code, 'controller data')
        return {'model': p[:20].split(b'\0')[0].decode('ascii', 'replace').strip(),
                'version': p[20:40].split(b'\0')[0].decode('ascii', 'replace').strip()}

    def controller_status(self):
        code, p = self.command(0x06, 0x01)
        if code:
            raise FinsError(code, 'controller status')
        out = {'status': {0: 'STOP', 1: 'RUN', 0x80: 'STANDBY'}.get(p[0], hex(p[0])) if p else '?',
               'mode': MODES.get(p[1], hex(p[1])) if len(p) > 1 else '?'}
        if len(p) >= 6:
            out['fatal'] = struct.unpack('>H', p[2:4])[0]
            out['non_fatal'] = struct.unpack('>H', p[4:6])[0]
        return out


class FinsUdpClient(FinsClient):
    def __init__(self, ip, port=9600, plc_node=None, local_node=None, local_port=0,
                 timeout=0.5, retries=1):
        self.ip, self.port = ip, port
        self.local_ip = local_ip_for(ip)
        self.plc_node = plc_node if plc_node is not None else int(ip.split('.')[-1])
        self.local_node = local_node if local_node is not None else int(self.local_ip.split('.')[-1])
        self.timeout, self.retries = timeout, retries
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if hasattr(socket, 'SIO_UDP_CONNRESET'):  # Windows: bo qua ICMP port unreachable
            self.sock.ioctl(socket.SIO_UDP_CONNRESET, False)
        self.sock.bind(('', local_port))
        self.sock.settimeout(timeout)
        self.desc = '%s:%d (node PLC %d, node may %d)' % (ip, port, self.plc_node, self.local_node)

    def close(self):
        self.sock.close()

    def _send(self, frame):
        self.sock.sendto(frame, (self.ip, self.port))

    def _recv(self):
        return self.sock.recvfrom(4096)[0]


class FinsUsbClient(FinsClient):
    """PLC cam USB, qua driver Omron. Moi lan chi 1 chuong trinh dung cong: CX-Programmer phai offline."""
    PORT = r'\\.\OMR0'   # shortcut: chi 1 PLC USB moi may, them tuy chon khi can OMR1
    desc = 'USB OMR0'

    def __init__(self, timeout=0.5, retries=1):
        self.timeout, self.retries = timeout, retries
        self.handle = None
        self.buf = bytearray()

    def close(self):
        if self.handle is not None:
            import _winapi
            _winapi.CloseHandle(self.handle)
            self.handle = None

    def _send(self, frame):
        self.buf.clear()
        self._write(toolbus_wrap(frame))

    def _recv(self):
        end = time.monotonic() + self.timeout
        while True:
            f = toolbus_unwrap(self.buf)
            if f is not None:
                return f
            left = end - time.monotonic()
            if left <= 0:
                raise socket.timeout('timed out')
            self.buf += self._read(left)

    def _write(self, data):
        import _winapi
        self._io(lambda h: _winapi.WriteFile(h, data, overlapped=True), self.timeout)

    def _read(self, timeout):
        import _winapi
        return self._io(lambda h: _winapi.ReadFile(h, 1024, overlapped=True), timeout)

    def _io(self, start, timeout):
        """1 lan doc/ghi co timeout. Loi cong (rut cap, dang bi chiem) -> dong lai de lan sau mo moi."""
        import _winapi
        try:
            if self.handle is None:
                self.handle = _winapi.CreateFile(self.PORT, _winapi.GENERIC_READ | _winapi.GENERIC_WRITE, 0, 0,
                                                 _winapi.OPEN_EXISTING, _winapi.FILE_FLAG_OVERLAPPED, 0)
            ov, _ = start(self.handle)
            if _winapi.WaitForSingleObject(ov.event, int(timeout * 1000)) != _winapi.WAIT_OBJECT_0:
                ov.cancel()
            n, err = ov.GetOverlappedResult(True)
        except OSError as e:
            self.close()
            raise FinsTimeout('cong %s: %s' % (self.desc, {
                2: 'khong thay PLC: kiem tra cap USB va nguon PLC',
                5: 'dang bi chiem: cho CX-Programmer offline',
                32: 'dang bi chiem: cho CX-Programmer offline'}.get(e.winerror, e))) from None
        if err == _winapi.ERROR_OPERATION_ABORTED:
            raise socket.timeout('timed out')
        buf = ov.getbuffer()
        return bytes(buf[:n]) if buf else b''
