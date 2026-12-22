"""Read-only fresh TCP subscription regression. No hardware output commands."""
import argparse
import json
import socket
import sys
import time

PID_FIELDS = {"sp", "pv", "out", "auto", "dev", "tol", "rampTime", "rampTarget",
              "ramp", "pvMin", "pvMax", "outputMin", "outputMax"}


def verify(host, port=7020, timeout=10):
    din = ain = logger = False
    relays, aouts, pids = set(), set(), set()
    with socket.create_connection((host, port), timeout=timeout) as sock:
        deadline = time.monotonic() + timeout
        reader = sock.makefile("rb")
        try:
            def receive():
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Subscription snapshot timeout")
                    sock.settimeout(remaining)
                    line = reader.readline()
                    if not line:
                        raise ConnectionError("Core closed subscription connection")
                    if line.strip():
                        return json.loads(line.decode("utf-8-sig"))

            def send(command, msg_id, payload=None):
                message = {"Command": command, "MsgId": msg_id,
                           "Payload": payload or {}, "Status": "", "Message": ""}
                sock.sendall((json.dumps(message) + "\n").encode("utf-8"))

            hello = receive()
            if hello["Command"] != 1:
                raise AssertionError("Expected Core Connect greeting")
            send(1, 1, {"version": int(hello["Payload"]["version"])})
            result = receive()
            if (result["Command"] != 60 or result["MsgId"] != 1 or
                    not result["Payload"].get("accepted")):
                raise AssertionError("Core rejected the connection")
            send(37, 2)
            # TCP Ping is processed after Subscribe. A Pong proves the server
            # has finished handling this subscription. No physical I/O is used
            # to provoke otherwise absent notifications.
            send(2, 3)
            while True:
                msg = receive()
                command, payload = msg["Command"], msg["Payload"]
                if command == 3 and msg["MsgId"] == 3:
                    break
                if command == 2:
                    send(3, msg["MsgId"])
                elif command == 38:
                    if len(payload.get("values", [])) == 8:
                        din = True
                elif command == 39:
                    if len(payload.get("values", [])) == 4:
                        ain = True
                elif command == 40 and "value" in payload:
                    relays.add(int(payload["channel"]))
                elif command == 41 and {"value", "auto"} <= payload.keys():
                    aouts.add(int(payload["channel"]))
                elif command == 42 and PID_FIELDS <= payload.get("values", {}).keys():
                    pids.add(int(payload["channel"]))
                elif command == 52 and {"status", "logging"} <= payload.keys():
                    logger = True
        finally:
            reader.close()
    missing = []
    if not din:
        missing.append("DIN array")
    if not ain:
        missing.append("AIN array")
    if relays != set(range(8)):
        missing.append(f"Relay channels {sorted(set(range(8)) - relays)}")
    if aouts != set(range(4)):
        missing.append(f"AOUT channels {sorted(set(range(4)) - aouts)}")
    if pids != set(range(4)):
        missing.append(f"Complete PID channels {sorted(set(range(4)) - pids)}")
    if not logger:
        missing.append("Logger status")
    if missing:
        raise AssertionError("Missing initial subscription messages: " + "; ".join(missing))
    print("PASS: 8 DIN, 4 AIN, 8 relays, 4 AOUT, all 4 complete PID snapshots and logger status")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host")
    parser.add_argument("--port", type=int, default=7020)
    args = parser.parse_args()
    try:
        for attempt in range(2):
            print(f"Fresh subscription {attempt + 1}: {args.host}")
            verify(args.host, args.port)
        print("SUBSCRIPTION SNAPSHOT: PASS (no output writes)")
    except (OSError, ValueError, KeyError, AssertionError) as exc:
        print(f"FAIL: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
