"""Кому принадлежит TCP-соединение: локальный порт -> PID (GetExtendedTcpTable)."""
import ctypes
import struct

_iphlp = ctypes.WinDLL("iphlpapi")
_TCP_TABLE_OWNER_PID_ALL = 5
AF_INET, AF_INET6 = 2, 23


def _table(family: int) -> bytes:
    size = ctypes.c_ulong(0)
    _iphlp.GetExtendedTcpTable(None, ctypes.byref(size), False, family, _TCP_TABLE_OWNER_PID_ALL, 0)
    for _ in range(5):
        buf = ctypes.create_string_buffer(size.value + 4096)
        size = ctypes.c_ulong(len(buf))
        if _iphlp.GetExtendedTcpTable(buf, ctypes.byref(size), False, family, _TCP_TABLE_OWNER_PID_ALL, 0) == 0:
            return buf.raw[:size.value]
    return b""


def pid_for_port(local_port: int, ipv6: bool = False) -> int | None:
    """PID процесса, у которого открыт TCP-сокет с этим локальным портом."""
    raw = _table(AF_INET6 if ipv6 else AF_INET)
    if len(raw) < 4:
        return None
    n = struct.unpack_from("<I", raw)[0]
    if ipv6:
        # MIB_TCP6ROW_OWNER_PID: 16s I I 16s I I I I  (56 байт)
        for row in struct.iter_unpack("<16sII16sIIII", raw[4:4 + n * 56]):
            if socket_port(row[2]) == local_port:
                return row[7]
    else:
        # MIB_TCPROW_OWNER_PID: state, laddr, lport, raddr, rport, pid (24 байта)
        for row in struct.iter_unpack("<IIIIII", raw[4:4 + n * 24]):
            if socket_port(row[2]) == local_port:
                return row[5]
    return None


def socket_port(dw: int) -> int:
    return ((dw & 0xFF) << 8) | ((dw >> 8) & 0xFF)
