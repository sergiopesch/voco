"""offset-reader.py MS: reads PRIMARY once, MS after each Insert press of VOCO's keyboard, as another program would.
Run as root. Prints how long after the press each read ended, and what it got."""
import glob, os, struct, subprocess, sys, time
size = struct.calcsize("llHHi")


def keyboard():
    for name in glob.glob("/sys/class/input/event*/device/name"):
        if "VOCO" in open(name).read():
            return "/dev/input/" + name.split("/")[4]


while True:
    while not (path := keyboard()):
        time.sleep(.2)
    try:
        fd = os.open(path, os.O_RDONLY)
        print("keyboard", path, flush=True)
        while event := os.read(fd, size):
            _, _, kind, code, value = struct.unpack("llHHi", event)
            if (kind, code, value) == (1, 110, 1):
                pressed = time.monotonic()
                time.sleep(int(sys.argv[1]) / 1000)
                r = subprocess.run(["xclip", "-selection", "primary", "-o"], timeout=2, capture_output=True)
                print(f"read {1000 * (time.monotonic() - pressed):.0f} ms after Insert, {r.stdout}", flush=True)
            elif (kind, code, value) == (1, 42, 0):
                print(f"shift up {1000 * (time.monotonic() - pressed):.0f} ms", flush=True)
    except (OSError, subprocess.TimeoutExpired) as error:
        print(error, flush=True); time.sleep(.5)
