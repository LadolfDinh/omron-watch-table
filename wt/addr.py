"""Dia chi PLC Omron CP2E va ma vung nho FINS (che do CS/CJ, dung cho CP1/CP2).

Dang dia chi trong mnemonic .cxt:
  0.05  100.02      bit CIO (dau vao < 100, dau ra >= 100)
  W15.01 H10.00     bit vung W / H / A
  D600 W100 H10     word
  T007 C050         timer / counter (bit hoan thanh + gia tri PV)
"""
import re
from dataclasses import dataclass

# Ma vung nho FINS (Memory Area Read 0101)
WORD_AREA = {'CIO': 0xB0, 'W': 0xB1, 'H': 0xB2, 'A': 0xB3, 'D': 0x82}
TC_PV = 0x89        # gia tri hien tai timer/counter (2 byte moi so)
TC_FLAG = 0x09      # co hoan thanh timer/counter (1 byte moi so)
COUNTER_BASE = 0x8000

AREA_ORDER = {'CIO': 0, 'W': 1, 'H': 2, 'A': 3, 'D': 4, 'T': 5, 'C': 6}

_BIT_RE = re.compile(r'^(W|H|A)?(\d{1,4})\.(\d{1,2})$')
_WORD_RE = re.compile(r'^(D|W|H|A)(\d{1,5})$')
_TC_RE = re.compile(r'^(T|C)(\d{1,4})$')


@dataclass(frozen=True, order=True)
class Addr:
    area: str       # 'CIO', 'W', 'H', 'A', 'D', 'T', 'C'
    word: int       # so word, hoac so timer/counter
    bit: int = -1   # -1 = word / timer / counter

    @property
    def is_bit(self):
        return self.bit >= 0

    @property
    def key(self):
        if self.area in ('T', 'C'):
            return '%s%03d' % (self.area, self.word)
        if self.is_bit:
            prefix = '' if self.area == 'CIO' else self.area
            return '%s%d.%02d' % (prefix, self.word, self.bit)
        return '%s%d' % ('' if self.area == 'CIO' else self.area, self.word)

    def sort_key(self):
        return (AREA_ORDER.get(self.area, 9), self.word, self.bit)

    def word_addr(self):
        """Dia chi word chua bit nay (de doc)."""
        return Addr(self.area, self.word)


def parse(text):
    """Chuoi toan hang -> Addr, hoac None neu la hang so / TR / co he thong / ten."""
    t = text.strip().upper()
    m = _BIT_RE.match(t)
    if m:
        bit = int(m.group(3))
        if bit > 15:
            return None
        return Addr(m.group(1) or 'CIO', int(m.group(2)), bit)
    m = _WORD_RE.match(t)
    if m:
        return Addr(m.group(1), int(m.group(2)))
    m = _TC_RE.match(t)
    if m:
        return Addr(m.group(1), int(m.group(2)))
    return None


def is_constant(text):
    return text[:1] in ('&', '#') or text[:2] in ('+&', '-&')


def is_zero_constant(text):
    return bool(re.match(r'^[&#][+-]?0+$', text.strip()))


def bcd_to_int(v):
    """Word BCD -> so nguyen, None neu khong phai BCD hop le."""
    out, mul = 0, 1
    while v:
        d = v & 0xF
        if d > 9:
            return None
        out += d * mul
        mul *= 10
        v >>= 4
    return out


def constant_value(text):
    """'&50' -> 50, '#50' -> 0x50 (hex/BCD), None neu khong phai hang."""
    t = text.strip()
    try:
        if t.startswith('&'):
            return int(t[1:])
        if t.startswith('#'):
            return int(t[1:], 16)
    except ValueError:
        return None
    return None
