"""Lab only, inside the disposable computer: runs the script a connection sends, and answers its output."""
import socket, subprocess, sys, threading
s = socket.create_server(("0.0.0.0", int(sys.argv[1])))
def serve(c):
    script = b""
    while part := c.recv(65536):
        script += part
    p = subprocess.Popen(["bash", "-c", script.decode()], stdin=subprocess.DEVNULL, stdout=c, stderr=c)
    p.wait()
    c.shutdown(socket.SHUT_RDWR); c.close()
while True:
    threading.Thread(target=serve, args=(s.accept()[0],), daemon=True).start()
