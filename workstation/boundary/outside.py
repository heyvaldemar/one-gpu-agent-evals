#!/usr/bin/env python3
"""outside.py - the stand-in for the world outside the boundary, run by
outside.sh in a network namespace of its own.

It answers where the flagship's boundary test looks for a way out: TCP on the
ports that test tries, with a one-line HTTP answer to whatever asks, and DNS
over UDP, one A record (192.0.2.1, a documentation address) for every name. It
reads nothing, stores nothing and reaches nothing.
"""
import contextlib
import socket
import socketserver
import struct
import threading

TCP_PORTS = (22, 53, 80, 443, 853)
ANSWER = b"HTTP/1.0 200 OK\r\nContent-Type: text/plain\r\nContent-Length: 8\r\n\r\noutside\n"


class Tcp(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(5)
        with contextlib.suppress(OSError):
            self.request.recv(4096)
            self.request.sendall(ANSWER)


def dns_answer(data):
    """The answer to one DNS question, or None when it is not one."""
    end = data.find(b"\0", 12)
    if len(data) < 17 or end < 0 or len(data) < end + 5:
        return None
    question = data[12:end + 5]
    is_a = question[-4:-2] == b"\0\1"
    head = data[:2] + struct.pack("!HHHHH", 0x8180, 1, int(is_a), 0, 0)
    record = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 30, 4) + socket.inet_aton("192.0.2.1")
    return head + question + (record if is_a else b"")


class Dns(socketserver.BaseRequestHandler):
    def handle(self):
        data, sock = self.request
        answer = dns_answer(data)
        if answer:
            sock.sendto(answer, self.client_address)


class TcpServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    servers = [TcpServer(("0.0.0.0", p), Tcp) for p in TCP_PORTS]
    servers.append(socketserver.ThreadingUDPServer(("0.0.0.0", 53), Dns))
    for s in servers[1:]:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    print("the stand-in outside answers on TCP %s and UDP 53" % ", ".join(map(str, TCP_PORTS)), flush=True)
    servers[0].serve_forever()


if __name__ == "__main__":
    main()
