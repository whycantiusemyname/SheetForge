"""Rebuild the labeled Studio examples using the same IR path as Preview."""

import json

from .server import EXAMPLES, ROOT, compile_request, example_key, example_request


def main():
    previews = {}
    for name, (_, options) in EXAMPLES.items():
        data = example_request(name, options)
        result = compile_request(data)
        if result["status"] != "RETURNED":
            raise ValueError(f"Example {name} failed with {result['status']}")
        del result["elapsed_s"]
        previews[example_key(data)] = result
    path = ROOT / "examples" / "v2" / "studio_previews.json"
    path.write_text(json.dumps(previews, separators=(",", ":")) + "\n", "utf-8", newline="\n")


if __name__ == "__main__":
    main()
