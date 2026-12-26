"""Compare Standard and Quick handoff payloads offline. Run with the project environment."""

import json
import statistics
import tempfile
import time
from pathlib import Path

from ccc_mcp.adapters.skills import install_skill
from ccc_mcp.infra.security import canonical
from ccc_mcp.service import CCCMCP

SKILLS = ("pinned", "a", "b", "c", "d")
BODIES = {key: f"Guide {i}.\n" + "Review the relevant tests.\n" * 400 for i, key in enumerate(SKILLS)}


def measure(service, compact, required):
    start = time.perf_counter()
    package = service.build_handoff("demo", "RD", compact_skills=compact, required_skill=required)
    size = len(canonical(package["content"]).encode())
    duration = (time.perf_counter() - start) * 1000
    guides = package["content"]["available_skills"]
    expected = {required} if required else set(SKILLS)
    assert len(guides) == len(expected) and {g["id"] for g in guides} == expected
    for guide in guides:
        if compact and not required:
            assert guide.get("content_omitted") and not guide["content"]
        else:
            assert guide["content"] == BODIES[guide["id"]].strip()
    return size, duration


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        repo = root / "repo"
        repo.mkdir()
        (repo / "README.md").write_text("Demo", encoding="utf-8")
        service = CCCMCP(root / "home")
        service.register_project(repo, "demo", "Compare task handoff sizes")
        for name in SKILLS:
            folder = root / name
            folder.mkdir()
            (folder / "SKILL.md").write_text(
                f"---\nname: {name}\ndescription: Example {name}\n---\n" + BODIES[name],
                encoding="utf-8")
            install_skill(service.home, str(folder))
        cases = {"standard": (False, None), "quick": (True, None),
                 "standard_pinned": (False, "pinned"), "quick_pinned": (True, "pinned")}
        samples = {mode: [] for mode in cases}
        for i in range(12):
            for mode in (list(samples) if i % 2 else reversed(samples)):
                point = measure(service, *cases[mode])
                if i >= 2:
                    samples[mode].append(point)
        result = {mode: {"content_bytes": statistics.median(s for s, _ in points),
                         "median_ms": round(statistics.median(t for _, t in points), 2)}
                  for mode, points in samples.items()}
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
