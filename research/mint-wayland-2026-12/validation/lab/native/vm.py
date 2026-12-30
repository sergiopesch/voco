#!/usr/bin/env python3
"""vm.py root|user SCRIPT: runs SCRIPT in the lab computer, as root or inside the signed-in user's session."""
import socket, sys
s = socket.create_connection(("127.0.0.1", 7000 if sys.argv[1] == "root" else 7001))
s.sendall(sys.argv[2].encode()); s.shutdown(socket.SHUT_WR)
try:
    while b := s.recv(65536):
        sys.stdout.buffer.write(b); sys.stdout.flush()
except ConnectionResetError: pass
