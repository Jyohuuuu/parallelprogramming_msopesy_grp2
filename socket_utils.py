import socket
import struct

def send_msg(sock, msg: bytes):
    """Sends a message over a socket, prefixed with its length."""
    header = struct.pack("!I", len(msg))
    sock.sendall(header + msg)

def recv_msg(sock):
    """Receives a message, reading the length header first."""
    header = recv_exact(sock, 4)
    if not header:
        return None
    msg_len = struct.unpack("!I", header)[0]
    return recv_exact(sock, msg_len)

def recv_exact(sock, n):
    """Helper function to ensure we read exactly n bytes from the socket."""
    data = bytearray()
    while len(data) < n:
        packet = sock.recv(n - len(data))
        if not packet:
            return None
        data.extend(packet)
    return bytes(data)