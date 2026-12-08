"""Минимальная ctypes-обёртка WinDivert 2.2 с пакетным приёмом/отправкой."""
import ctypes
from ctypes import wintypes

from .. import paths

ADDR_SIZE = 80          # sizeof(WINDIVERT_ADDRESS)
BATCH = 64
BUF_SIZE = 1 << 20
INVALID_HANDLE = ctypes.c_void_p(-1).value

_dll = None


def dll():
    global _dll
    if _dll is None:
        d = ctypes.WinDLL(str(paths.WINDIVERT_DLL), use_last_error=True)
        d.WinDivertOpen.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int16, ctypes.c_uint64]
        d.WinDivertOpen.restype = wintypes.HANDLE
        d.WinDivertRecvEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_uint),
                                      ctypes.c_uint64, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p]
        d.WinDivertRecvEx.restype = wintypes.BOOL
        d.WinDivertSendEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_uint),
                                      ctypes.c_uint64, ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p]
        d.WinDivertSendEx.restype = wintypes.BOOL
        d.WinDivertHelperCalcChecksums.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint64]
        d.WinDivertShutdown.argtypes = [wintypes.HANDLE, ctypes.c_int]
        d.WinDivertClose.argtypes = [wintypes.HANDLE]
        d.WinDivertSetParam.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_uint64]
        _dll = d
    return _dll


class Handle:
    """Хэндл сетевого уровня. Буферы переиспользуются: recv() отдаёт memoryview на них."""

    def __init__(self, filter_: str, priority: int = 0):
        d = dll()
        h = d.WinDivertOpen(filter_.encode(), 0, priority, 0)
        if not h or h == INVALID_HANDLE:
            raise OSError(ctypes.get_last_error(), "WinDivertOpen: нужен запуск от администратора")
        self.h = h
        d.WinDivertSetParam(h, 0, 16384)        # QUEUE_LENGTH
        d.WinDivertSetParam(h, 2, 33554432)     # QUEUE_SIZE
        self.pkt = (ctypes.c_char * BUF_SIZE)()
        self.addr = (ctypes.c_char * (ADDR_SIZE * BATCH))()
        self.pv = memoryview(self.pkt).cast("B")
        self.av = memoryview(self.addr).cast("B")

    def recv(self) -> tuple[int, int]:
        """Блокирует до прихода пакетов. Возвращает (байт пакетов, число пакетов)."""
        rl, al = ctypes.c_uint(0), ctypes.c_uint(ADDR_SIZE * BATCH)
        if not dll().WinDivertRecvEx(self.h, self.pkt, BUF_SIZE, ctypes.byref(rl), 0, self.addr,
                                     ctypes.byref(al), None):
            raise OSError(ctypes.get_last_error(), "WinDivertRecvEx")
        return rl.value, al.value // ADDR_SIZE

    def send(self, pkt, length: int, addr, count: int) -> None:
        dll().WinDivertSendEx(self.h, pkt, length, None, 0, addr, count * ADDR_SIZE, None)

    def checksums(self, pkt_off: int, length: int, addr_off: int) -> None:
        dll().WinDivertHelperCalcChecksums(ctypes.byref(self.pkt, pkt_off), length,
                                           ctypes.byref(self.addr, addr_off), 0)

    def close(self) -> None:
        if self.h:
            dll().WinDivertShutdown(self.h, 3)
            dll().WinDivertClose(self.h)
            self.h = None
