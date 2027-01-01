import sys
from pathlib import Path


def sanitize_release_notes(text):
  lines = text.splitlines()
  if (
      len(lines) >= 2
      and lines[0].strip() in ("```", "```markdown")
      and lines[-1].strip() == "```"
  ):
    cleaned = "\n".join(lines[1:-1]).strip()
    if cleaned:
      return cleaned + "\n"
  return text


def main():
  if len(sys.argv) != 2:
    raise SystemExit("usage: sanitize_release_notes.py <markdown-file>")
  path = Path(sys.argv[1])
  with path.open("r", encoding="utf-8", newline="") as source:
    text = source.read()
  with path.open("w", encoding="utf-8", newline="") as output:
    output.write(sanitize_release_notes(text))


if __name__ == "__main__":
  main()
