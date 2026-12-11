import argparse
from . import BlackBox

def main():
    p = argparse.ArgumentParser(description="Validate and inspect a recording without printing payloads")
    p.add_argument("recording")
    args = p.parse_args()
    box = BlackBox(args.recording, "replay")
    for e in box.events:
        print(f"{e['seq']:04d} {e['status']:5s} {e['name']!r}")
    print(f"{len(box.events)} boundaries; schema valid")

if __name__ == "__main__":
    main()
