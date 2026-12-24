import argparse

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Project briefings from live sources.")
    parser.add_argument("command", nargs="?", choices=["serve"], default="serve")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run("threadline.app:create_app", factory=True, host="127.0.0.1", port=args.port)
