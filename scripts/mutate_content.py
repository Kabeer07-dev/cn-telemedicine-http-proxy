#!/usr/bin/env python3
"""
scripts/mutate_content.py - Touch or mutate static content to test cache invalidation.
Usage:
    python3 scripts/mutate_content.py <relative_path> [--touch-only]
Example:
    python3 scripts/mutate_content.py static/css/style.css
    python3 scripts/mutate_content.py api/slots.json
"""

import sys
import os
import time

def mutate_file(rel_path: str, touch_only: bool = False):
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    target_path = os.path.join(root_dir, "src", "server", "data", rel_path)

    if not os.path.exists(target_path):
        print(f"Error: Target file {target_path} does not exist.", file=sys.stderr)
        sys.exit(1)

    if touch_only:
        # Just update mtime to now
        os.utime(target_path, None)
        print(f"[OK] Touched {rel_path} (mtime updated).")
        return

    # Mutate content by appending a small timestamped comment or whitespace
    ext = os.path.splitext(rel_path)[1].lower()
    stamp = f"/* mutated at {time.time()} */\n"
    if ext in (".css", ".js"):
        with open(target_path, "a", encoding="utf-8") as f:
            f.write(f"\n{stamp}")
    elif ext == ".json":
        # For JSON, parse and add a mutation_counter or touch
        with open(target_path, "r", encoding="utf-8") as f:
            data = f.read()
        import json
        try:
            obj = json.loads(data)
            obj["_cache_buster"] = time.time()
            with open(target_path, "w", encoding="utf-8") as f:
                json.dump(obj, f, indent=2)
        except Exception:
            with open(target_path, "a", encoding="utf-8") as f:
                f.write(" ")
    else:
        # Binary or other
        with open(target_path, "ab") as f:
            f.write(b"\x00")

    os.utime(target_path, None)
    print(f"[OK] Mutated content and updated mtime for {rel_path}.")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: mutate_content.py <relative_path> [--touch-only]")
        sys.exit(1)
    
    path_arg = sys.argv[1]
    is_touch = "--touch-only" in sys.argv
    mutate_file(path_arg, is_touch)
