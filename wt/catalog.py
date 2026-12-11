"""Lap danh sach theo doi (watch list) tu chuong trinh .cxt bang phan tich ghi/doc.

Phan loai:
  input         dau vao CIO (word < 100)
  output        dau ra CIO (word >= 100)
  bit_status    bit W/H/A do chuong trinh ghi (OUT/SET/KEEP/DIFU...)
  bit_external  bit chuong trinh chi doc hoac chi RSET -> do HMI/SCADA dat (nut nhan, xung)
  reg_status    thanh ghi chuong trinh ghi gia tri (buoc, ma loi, dem...)
  reg_in        thanh ghi chuong trinh chi doc (hoac chi xoa ve 0) -> HMI/SCADA ghi vao
  reg_out       thanh ghi chuong trinh ghi nhung khong doc -> gui cho HMI/SCADA
  timer, counter
  other         co trong bang symbol nhung chuong trinh khong dung
"""
import re
from dataclasses import dataclass, field

from . import addr as A

CATEGORIES = [
    ('input', 'Dau vao'),
    ('output', 'Dau ra'),
    ('bit_status', 'Bit trang thai (PLC ghi)'),
    ('bit_external', 'Bit tu HMI/SCADA (PLC chi doc/xoa)'),
    ('reg_status', 'Thanh ghi trang thai'),
    ('reg_in', 'Thanh ghi giao tiep vao (HMI/SCADA ghi)'),
    ('reg_out', 'Thanh ghi giao tiep ra (PLC ghi cho HMI/SCADA)'),
    ('timer', 'Timer'),
    ('counter', 'Counter'),
    ('other', 'Khai bao nhung chuong trinh khong dung'),
]

BIT_READ = {'LD', 'LDNOT', 'AND', 'ANDNOT', 'OR', 'ORNOT'}
BIT_WRITE = {'OUT', 'OUTNOT', 'SET', 'RSET', 'KEEP', 'DIFU', 'DIFD'}
TIMER_INS = {'TIM', 'TIMH', 'TMHH', 'TIMX', 'TIMHX', 'TMHHX', 'TTIM', 'TIML', 'TIMU', 'TMUH'}
COUNTER_INS = {'CNT', 'CNTX', 'CNTR', 'CNTRX'}
NO_OPS = {'ANDLD', 'ORLD', 'IL', 'ILC', 'END', 'JMP', 'JME', 'NOP', 'MILH', 'MILR', 'MILC'}
CMP_RE = re.compile(r'^(LD|AND|OR)(=|<>|<|>|<=|>=)(L)?$')
# lenh: (chi so toan hang doc, chi so toan hang ghi, so word moi toan hang)
WORD_OPS = {
    'MOV': ([0], [1], 1), 'MOVL': ([0], [1], 2), 'MVN': ([0], [1], 1),
    'BIN': ([0], [1], 1), 'BCD': ([0], [1], 1), 'BINL': ([0], [1], 2), 'BCDL': ([0], [1], 2),
    'ANDW': ([0, 1], [2], 1), 'ORW': ([0, 1], [2], 1), 'XORW': ([0, 1], [2], 1),
    'ANDL': ([0, 1], [2], 2), 'ORWL': ([0, 1], [2], 2),
    '++': ([0], [0], 1), '--': ([0], [0], 1), '++L': ([0], [0], 2), '--L': ([0], [0], 2),
    '++B': ([0], [0], 1), '--B': ([0], [0], 1), 'INC': ([0], [0], 1), 'DEC': ([0], [0], 1),
    '+': ([0, 1], [2], 1), '-': ([0, 1], [2], 1), '+L': ([0, 1], [2], 2), '-L': ([0, 1], [2], 2),
    '+B': ([0, 1], [2], 1), '-B': ([0, 1], [2], 1),
    '*': ([0, 1], [2], 2), '/': ([0, 1], [2], 2),
    'CMP': ([0, 1], [], 1), 'CMPL': ([0, 1], [], 2),
}
HMI_WORDS = re.compile(r'\b(HMI|SCADA|RFID|MACRO|THE|UID|TRANG)\b', re.I)


@dataclass
class Entry:
    key: str
    addr: A.Addr
    kind: str                     # 'bit' | 'word' | 'timer' | 'counter'
    category: str = ''
    comment: str = ''
    symbol: str = ''              # comment trong bang symbol (neu co nghia)
    writers: list = field(default_factory=list)   # [(ref, instr, clear_only)]
    readers: list = field(default_factory=list)   # [(ref, instr)]
    sv: str = ''                  # gia tri dat timer/counter
    dword: bool = False           # word thap cua cap 32 bit (word+1 la word cao)
    tags: list = field(default_factory=list)

    @property
    def refs(self):
        return len({r for r, *_ in self.writers} | {r for r, *_ in self.readers})

    def to_meta(self):
        return {
            'key': self.key, 'kind': self.kind, 'cat': self.category,
            'comment': self.comment, 'symbol': self.symbol, 'sv': self.sv, 'dword': self.dword,
            'tags': self.tags, 'refs': self.refs,
            'writers': sorted({r for r, *_ in self.writers}),
            'readers': sorted({r for r, *_ in self.readers}),
        }


@dataclass
class Catalog:
    program: object
    entries: list
    unknown_instr: dict           # lenh chua biet vai tro toan hang -> so lan

    def by_key(self):
        return {e.key: e for e in self.entries}


def norm_instr(token):
    t = re.sub(r'^[@%!]+', '', token)
    return re.sub(r'\(\d+\)$', '', t)


def build(prog):
    entries = {}
    unknown = {}
    sym_by_name = {s.name: s.addr for s in prog.symbols if s.name and s.addr}

    def get(a, kind):
        e = entries.get(a.key)
        if e is None:
            e = entries[a.key] = Entry(a.key, a, kind)
        return e

    def resolve(op):
        a = A.parse(op)
        if a is None and op in sym_by_name:
            a = A.parse(sym_by_name[op])
        return a

    def touch(op, ref, instr, write, width=1, clear=False):
        a = resolve(op.lstrip('@*'))
        if a is None:
            return
        if a.area in ('T', 'C'):
            e = get(a, 'timer' if a.area == 'T' else 'counter')
        else:
            e = get(a, 'bit' if a.is_bit else 'word')
        (e.writers if write else e.readers).append((ref, instr, clear) if write else (ref, instr))
        if width == 2 and not a.is_bit and a.area not in ('T', 'C'):
            e.dword = True
            hi = get(A.Addr(a.area, a.word + 1), 'word')
            (hi.writers if write else hi.readers).append((ref, instr, clear) if write else (ref, instr))

    for r in prog.rungs:
        ref = r.ref
        for line in r.lines:
            parts = line.split()
            ins = norm_instr(parts[0])
            ops = parts[1:]
            if ins in NO_OPS:
                continue
            if ins in BIT_READ:
                for o in ops[:1]:
                    touch(o, ref, ins, False)
            elif ins in BIT_WRITE:
                for o in ops[:1]:
                    touch(o, ref, ins, True, clear=(ins == 'RSET'))
            elif ins in TIMER_INS or ins in COUNTER_INS:
                if ops:
                    area = 'T' if ins in TIMER_INS else 'C'
                    digits = re.sub(r'\D', '', ops[0])
                    if digits:
                        e = get(A.Addr(area, int(digits)), 'timer' if area == 'T' else 'counter')
                        e.writers.append((ref, ins, False))
                        if len(ops) > 1:
                            if A.is_constant(ops[1]):
                                e.sv = ops[1]
                            else:
                                touch(ops[1], ref, ins, False)
                                e.sv = ops[1]
            elif CMP_RE.match(ins):
                width = 2 if CMP_RE.match(ins).group(3) else 1
                for o in ops[:2]:
                    touch(o, ref, ins, False, width)
            elif ins in WORD_OPS:
                rd, wr, width = WORD_OPS[ins]
                src_zero = bool(ops) and A.is_zero_constant(ops[0]) and ins in ('MOV', 'MOVL')
                for i in rd:
                    if i < len(ops) and i not in wr:
                        touch(ops[i], ref, ins, False, width)
                for i in wr:
                    if i < len(ops):
                        touch(ops[i], ref, ins, True, width, clear=src_zero)
                        if i in rd:
                            touch(ops[i], ref, ins, False, width)
            else:
                unknown[ins] = unknown.get(ins, 0) + 1
                for o in ops:
                    touch(o, ref, ins, False)

    # bang symbol: comment co nghia + I/O / thanh ghi khai bao nhung khong dung
    for s in prog.symbols:
        a = A.parse(s.addr)
        if a is None:
            continue
        meaningful = s.comment and s.comment.upper() != a.key and s.name.upper() != 'BOOL'
        e = entries.get(a.key)
        if e is None:
            if not meaningful and a.area != 'CIO':
                continue
            kind = 'timer' if a.area == 'T' else 'counter' if a.area == 'C' else 'bit' if a.is_bit else 'word'
            e = entries[a.key] = Entry(a.key, a, kind)
        if meaningful:
            e.symbol = s.comment

    rung_com = {r.ref: r.comment for r in prog.rungs}
    # bit thuoc word bi ghi ca word (MOV/ANDW... khac 0) cung la bit PLC ghi
    word_written = {e.addr for e in entries.values()
                    if e.kind == 'word' and any(not w[2] for w in e.writers)}
    for e in entries.values():
        e.category = _classify(e, e.addr.is_bit and e.addr.word_addr() in word_written)
        e.comment = e.symbol or _first_comment(e.writers, rung_com) or _first_comment(e.readers, rung_com)
        text = ' '.join([e.comment] + [rung_com.get(r, '') for r, *_ in e.writers[:3]])
        e.tags = sorted({m.upper() for m in HMI_WORDS.findall(text)} & {'HMI', 'SCADA', 'RFID'})
    ordered = sorted(entries.values(), key=lambda e: e.addr.sort_key())
    return Catalog(prog, ordered, unknown)


def _first_comment(refs, rung_com):
    for r, *_ in refs:
        c = rung_com.get(r, '')
        if c:
            return c
    return ''


def _classify(e, word_written=False):
    if e.kind == 'timer':
        return 'timer'
    if e.kind == 'counter':
        return 'counter'
    a = e.addr
    if not e.writers and not e.readers:
        return ('input' if a.word < 100 else 'output') if a.area == 'CIO' and a.is_bit else 'other'
    if a.area == 'CIO' and a.is_bit:
        return 'input' if a.word < 100 else 'output'
    real_writes = [w for w in e.writers if not w[2]]
    if e.kind == 'bit':
        return 'bit_status' if (real_writes or word_written) else 'bit_external'
    if not real_writes:
        return 'reg_in'
    if not e.readers:
        return 'reg_out'
    return 'reg_status'
