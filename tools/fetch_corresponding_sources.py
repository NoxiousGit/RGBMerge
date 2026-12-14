"""Fetch and verify the exact upstream sources for the bundled GPL and LGPL modules."""
from hashlib import sha256
from pathlib import Path
import sys
from urllib.request import urlopen

SOURCES = [
    (
        "openrgb-python-0.3.6.tar.gz",
        "https://files.pythonhosted.org/packages/42/f9/c6c300903da4f2da84728218e93d805c811435a88170d37d8bc6cf39fb93/openrgb-python-0.3.6.tar.gz",
        "f3a8f2f21a0e810a1c74279aa6369114ef4f2b1fd35bd91c375e9429258d569b",
    ),
    (
        "pystray-0.19.5.tar.gz",
        "https://codeload.github.com/moses-palmer/pystray/tar.gz/refs/tags/v0.19.5",
        "2ab6bd15c14b400c9e8271a82c9de8adc0f1a0cacfc14080bdd4fb42bb88ec92",
    ),
]


def main(destination):
    destination.mkdir(parents=True, exist_ok=True)
    manifest = []
    for filename, url, expected in SOURCES:
        with urlopen(url, timeout=30) as response:
            data = response.read()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f"Source distribution integrity check failed for {filename}")
        (destination / filename).write_bytes(data)
        manifest.append(f"{expected}  {filename}")
    (destination / "SHA256SUMS").write_text("\n".join(manifest) + "\n", encoding="ascii")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
