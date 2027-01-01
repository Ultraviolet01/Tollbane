"""Try Tollbane, or check that everything works. It needs Python 3.12 or newer. No account, no key, no questions.

  python3 start.py          play the demo: a whole practice cancellation in the terminal
  python3 start.py test     run every automated test
  python3 start.py check    everything: the tests, the demo, and whether the live site answers

Checked on Linux. On Windows, use WSL. The first run installs what it needs into .venv, in this folder only.
It ends with code 0 when all is well, and 1 when something failed.
"""
import hashlib
import os
import re
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(HERE, ".venv")
PYTHON = os.path.join(VENV, *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))
LISTS = ("requirements.txt", "requirements-dev.txt")
SITE = "https://tollbane-b7rha.sprites.app"
CLEAN = {k: v for k, v in os.environ.items() if not re.search(r"_URL$|^TOLLBANE_|^AI_|^GOOGLE_|^AGENTMAIL_|^VAPI_", k)}   # your own settings stay out of it
CLEAN["PYTHONIOENCODING"] = "utf-8"


def run(*words, **more):
    return subprocess.run([PYTHON, *words], cwd=HERE, env=CLEAN, **more)


def quiet(*words):
    done = run(*words, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return done.returncode, done.stdout.decode("utf-8", "replace")


def install():
    """Only when the lists of libraries have changed. Every file has to match its fingerprint."""
    mark, want = os.path.join(VENV, "installed"), hashlib.sha256()
    for name in LISTS:
        with open(os.path.join(HERE, name), "rb") as f:
            want.update(f.read())
    try:
        with open(mark) as f:
            if f.read() == want.hexdigest() and os.path.exists(PYTHON):
                return
    except OSError:
        pass
    print("Installing what it needs into .venv, once...", flush=True)
    if not os.path.exists(PYTHON) and subprocess.call([sys.executable, "-m", "venv", VENV]):
        sys.exit("Python could not make a .venv folder. On Ubuntu or Debian, run this first: sudo apt install python3-venv")
    lists = [w for name in LISTS for w in ("-r", name)]
    if run("-m", "pip", "install", "-q", "--disable-pip-version-check", "--require-hashes", *lists).returncode:
        sys.exit("The libraries could not be installed. Is this computer online?")
    with open(mark, "w") as f:
        f.write(want.hexdigest())


def tests():
    """Side by side, because one after another takes minutes."""
    code, out = quiet("-m", "pytest", "--collect-only", "-q")
    names = list(dict.fromkeys(line.split("[")[0].strip() for line in out.splitlines() if "::" in line))
    if code or not names:
        print(out)
        return False, "the tests could not be read"
    groups = [names[i::4] for i in range(4)]
    with ThreadPoolExecutor(4) as pool:
        ends = list(pool.map(lambda g: quiet("-m", "pytest", "-q", "-p", "no:cacheprovider", *g), groups))
    for code, out in ends:
        if code:
            print(out)
    count = {word: sum(int(n) for _, out in ends for n in re.findall(r"(\d+) " + word, out.strip().splitlines()[-1])) for word in ("passed", "failed", "error", "skipped")}
    said = ", ".join(f"{n} {word}" for word, n in count.items() if n)
    if count["skipped"]:
        said += " (install tesseract-ocr to run the ones that read a picture)"
    return not any(code for code, _ in ends), said


def demo():
    code, out = quiet("-m", "tollbane", "demo")
    good = not code and "nobody has changed this history" in out
    if not good:
        print(out)
    return good, "a whole practice cancellation, and its history is unchanged" if good else "it did not finish"


def site():
    for path in ("/health", "/", "/privacy"):
        try:
            with urllib.request.urlopen(urllib.request.Request(SITE + path, headers={"User-Agent": "Tollbane-check"}), timeout=60) as r:
                r.read()
        except OSError as err:
            return None, f"{SITE}{path} did not answer ({type(err).__name__}). Is this computer online?"
    return True, SITE + " answers"


def main():
    if sys.version_info < (3, 12):
        sys.exit("Tollbane needs Python 3.12 or newer. This is " + sys.version.split()[0] + ". Get it at https://www.python.org/downloads/")
    what = sys.argv[1] if len(sys.argv) > 1 else "demo"
    if what not in ("demo", "test", "check") or len(sys.argv) > 2:
        sys.exit(__doc__)
    install()
    if what == "demo":
        sys.exit(run("-m", "tollbane", "demo").returncode)
    start, bad = time.time(), False
    for name, step in (("Tests", tests), ("Demo", demo), ("Live site", site))[:1 if what == "test" else 3]:
        print(f"{name}...", flush=True)
        good, said = step()
        bad |= good is False
        print(f"  {'OK' if good else 'NOT CHECKED' if good is None else 'FAILED'}: {said}", flush=True)
    print(f"\n{'Something failed. See above.' if bad else 'All good.'} It took {time.time() - start:.0f} seconds.")
    sys.exit(int(bad))


if __name__ == "__main__":
    main()
