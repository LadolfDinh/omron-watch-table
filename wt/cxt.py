"""Doc file .cxt (CX-Programmer text export): thong tin PLC, bang symbol, rung va mnemonic.

Dinh dang: "$?St$Bk?_#[N]" mo/dong chuoi nhieu dong (SL mnemonic, comment...),
marker dong co the nam giua dong. Rung trong FunctionBlocks bi bo qua (bien cuc bo).
"""
import csv
import re
from dataclasses import dataclass, field

MARK_RE = re.compile(rb'\$\?St\$Bk\?_#\[(\d+)\]')
MARK_TEXT_RE = re.compile(r'\$\?St\$Bk\?_#\[\d+\]')
RUNG_RE = re.compile(r'^R\[(\d+)\]:=$')


@dataclass
class Rung:
    section: str
    index: int
    comment: str
    lines: list          # mnemonic (khong gom dong comment ')
    line_no: int         # dong mo SL trong file (1-based)

    @property
    def ref(self):
        return '%s/R%d' % (self.section, self.index)


@dataclass
class Symbol:
    name: str
    addr: str
    dtype: str
    comment: str


@dataclass
class Program:
    path: str
    name: str = ''
    device: str = ''
    ip: str = ''
    usb: bool = False
    encoding: str = 'ascii'
    symbols: list = field(default_factory=list)
    rungs: list = field(default_factory=list)


def _decode(raw):
    for enc in ('ascii', 'utf-8'):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return raw.decode('gbk', errors='replace'), 'gbk'


def _value(line):
    """'   Com:="abc";' -> 'abc'"""
    m = re.search(r':="(.*)";\s*$', line)
    return m.group(1) if m else ''


def load(path):
    with open(path, 'rb') as f:
        raw = f.read()
    text, enc = _decode(raw)
    prog = Program(path=path, encoding=enc)

    head = text[:20000]
    m = re.search(r'^Name:="([^"]*)"', head, re.M)
    prog.name = m.group(1) if m else ''
    m = re.search(r'DEV:([^;"]+)', head)
    prog.device = m.group(1) if m else ''
    m = re.search(r'IPADDR:([\d.]+)', head)
    prog.ip = m.group(1) if m else ''
    prog.usb = 'NET:SYNCUSB' in head

    marks = list(MARK_RE.finditer(raw))
    if len(marks) % 2:
        raise ValueError('%s: so marker le, file hong' % path)
    masked = bytearray(raw)
    sl_by_line = {}  # dong cua marker mo (0-based) -> noi dung SL
    for i in range(0, len(marks), 2):
        a, b = marks[i], marks[i + 1]
        if a.group(1) != b.group(1):
            raise ValueError('%s: marker #[%s] khong co cap' % (path, a.group(1).decode()))
        before = raw[max(0, a.start() - 80):a.start()].rstrip()
        if before.endswith(b'SL:='):
            sl_by_line[raw.count(b'\n', 0, a.start())] = raw[a.end():b.start()]
        masked[a.start():b.end()] = re.sub(rb'[^\r\n]', b' ', raw[a.start():b.end()])

    raw_lines = text.split('\n')
    mlines = masked.decode('latin-1').split('\n')
    depth, fb_depth = 0, None
    pending = None
    sec, ridx, com = '', -1, ''
    global_list = None  # (start_line, end_line)
    list_start = None
    for i, ml in enumerate(mlines):
        s = ml.strip()
        if i in sl_by_line:
            if fb_depth is None and ridx >= 0:
                body, _ = _decode(sl_by_line[i])
                lines = [x.strip() for x in body.replace('\r', '').split('\n')]
                prog.rungs.append(Rung(sec, ridx, com, [x for x in lines if x and not x.startswith("'")], i + 1))
            continue
        if not s:
            continue
        if s == 'BEGIN':
            depth += 1
            if pending == 'FunctionBlocks':
                fb_depth = depth
            pending = None
        elif s == 'END;':
            if fb_depth == depth:
                fb_depth = None
            depth -= 1
        elif s.startswith('BEGIN_LIST_$#['):
            if pending == 'VariableList' and global_list is None:
                list_start = i
        elif s.startswith('END_LIST_$#['):
            if list_start is not None and global_list is None:
                global_list = (list_start, i)
                list_start = None
        elif s.endswith(':='):
            pending = s[:-2]
            m = RUNG_RE.match(s)
            if m:
                ridx, com = int(m.group(1)), ''
        elif s.startswith('SecName:='):
            sec, ridx = _value(raw_lines[i]), -1
        elif s.startswith('Com:='):
            com = _value(raw_lines[i])

    if global_list:
        prog.symbols = _parse_symbols(raw_lines[global_list[0] + 1:global_list[1]])
    return prog


def _parse_symbols(lines):
    rows, buf = [], ''
    for ln in lines:
        ln = MARK_TEXT_RE.sub('', ln.rstrip('\r'))
        buf = (buf + ' ' + ln.strip()) if buf else ln.strip()
        if buf.endswith(';'):
            rows.append(buf[:-1])
            buf = ''
    out = []
    for row in rows:
        try:
            f = next(csv.reader([row]))
        except (csv.Error, StopIteration):
            continue
        if len(f) < 3 or not f[1].strip():
            continue
        out.append(Symbol(f[0].strip(), f[1].strip(), f[2].strip(), f[-1].strip() if len(f) > 3 else ''))
    return out
