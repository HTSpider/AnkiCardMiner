"""Step 5 test against a simulated console on this PC. Never touches the real console."""
import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent / "miner"))  # the program lives in miner
import io
import socket
import threading
import time
from pathlib import Path

from PIL import Image

from capture import find_dialogue_box
from font_labels import ALL_LABELS
from font_match import load_font, read_text
from ntr import BOTTOM, TOP, Assembler, Stream, send_start, start_packet

HERE = Path(__file__).parent
TEST_PORT = 18001
PACKET_DATA = 1444
failures = 0


def check(name, passed, detail=""):
    global failures
    failures += not passed
    print(("PASS " if passed else "FAIL ") + name, detail)


def jpeg_on_side(image):
    """What NTR sends: lying on its side, as a JPEG."""
    buffer = io.BytesIO()
    image.convert("RGB").transpose(Image.ROTATE_270).save(buffer, "JPEG", quality=90)
    return buffer.getvalue()


def packets(jpeg, frame, top=True):
    pieces = [jpeg[i : i + PACKET_DATA] for i in range(0, len(jpeg), PACKET_DATA)]
    result = []
    for number, piece in enumerate(pieces):
        last = number == len(pieces) - 1
        flags = (0x10 if last else 0) | (1 if top else 0)
        result.append(bytes([frame, flags, 2, number & 0xFF]) + piece)
    return result


# 1. The start command matches the layout in Snickerstream's source.
expected = bytes.fromhex("78563412B80B00000000000085030000" + "05010000" + "5A0000000000" + "28") + bytes(57)
check("start command is exact", start_packet() == expected and len(expected) == 84)

# 2. Connect, wait, reconnect, against a pretend console.
server = socket.socket()
server.bind(("127.0.0.1", 0))
server.listen()
received, connections = [], []


def pretend_console():
    for _ in range(2):
        connection, _ = server.accept()
        connections.append(time.time())
        received.append(connection.recv(200))
        connection.close()


thread = threading.Thread(target=pretend_console, daemon=True)
thread.start()
send_start("127.0.0.1", server.getsockname()[1], wait=0.3)
thread.join(3)
check("sends command, disconnects, reconnects", len(connections) == 2 and received[0] == start_packet() and received[1] == b"")

# 3. Reassembly on its own.
image = Image.open(HERE / "test_images" / "3DSnickerStream-2026-11-01_16-29-58.png").convert("RGB").resize((400, 240))
jpeg = jpeg_on_side(image)
parts = packets(jpeg, 7)
assembler = Assembler()
out = [assembler.add(p) for p in parts]
check("rebuilds a whole picture", out[-1] == jpeg, f"({len(parts)} packets)")
assembler = Assembler()
out = [assembler.add(p) for i, p in enumerate(parts) if i != 1]
check("drops a picture that lost a packet", all(o is None for o in out))
after = [assembler.add(p) for p in packets(jpeg, 8)]
check("recovers on the next picture", after[-1] == jpeg)
order = parts[:]
order[1], order[2] = order[2], order[1]
assembler = Assembler()
check("drops out-of-order packets", all(assembler.add(p) is None for p in order))

# 4. A real network stream, then the same reading code as the app.
stream = Stream(TEST_PORT)
check("can listen", stream.listen())
second = Stream(TEST_PORT)
check("second listener is refused, as when the viewer is open", not second.listen())
letters, squares = load_font(_Path(__file__).resolve().parent.parent / "user-data" / "font.npz")
sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
bottom = Image.new("RGB", (320, 240), (40, 40, 40))
for frame in range(5):
    for packet in packets(jpeg, frame):
        sender.sendto(packet, ("127.0.0.1", TEST_PORT))
        time.sleep(0.0005)
    for packet in packets(jpeg_on_side(bottom), frame, top=False):
        sender.sendto(packet, ("127.0.0.1", TEST_PORT))
time.sleep(0.2)
top_frame = stream.picture(TOP)
bottom_frame = stream.picture(BOTTOM)
check("top picture is upright 400x240", top_frame is not None and top_frame.size == (400, 240))
check("bottom picture is upright 320x240", bottom_frame is not None and bottom_frame.size == (320, 240))
box = find_dialogue_box(top_frame)
check("finds the dialogue box in a stream picture", box is not None, str(box))
if box:
    cells = read_text(top_frame, box, letters, squares)
    text = "/".join("".join(c[0] for c in line if c) for line in cells)
    want = ALL_LABELS["3DSnickerStream-2026-11-01_16-29-58.png".replace("3DSnickerStream-2026-11-01_16-29-58", "3DSnickerStream-2026-11-01_16-29-58")]
    check("reads the sentence correctly", text == want, text)
time.sleep(2.1)
check("old pictures expire when the stream stops", stream.picture(TOP) is None)
stream.stop()
print("\nFailures:", failures)
